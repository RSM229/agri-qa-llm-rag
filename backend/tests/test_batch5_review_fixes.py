"""Batch 5 regressions using isolated databases and controlled inference."""
import asyncio
import base64
import io
import tempfile
import time
import multiprocessing
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, UploadFile
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from app.database import Base, enable_sqlite_foreign_keys
from app.models.db_models import Diagnosis, Message, SystemLog, CaseRecord, FileMeta
from app.routers import chat, expert, files
from app.services.storage_service import StorageService
from app.services.ai.diagnosis import split_diagnosis_sections
from app.services.ai.image_worker import bounded_image_inference


class BatchFiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine('sqlite:///' + str(Path(self.temp.name) / 'db.sqlite'))
        event.listen(self.engine, 'connect', enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        self.owner_id = self.storage.create_user('owner', 'unused').id
        self.expert_id = self.storage.create_user('expert', 'unused', role='expert').id
        self.session_id = self.storage.create_session(self.owner_id).id
        output = io.BytesIO()
        Image.new('RGB', (120, 120)).save(output, format='PNG')
        self.png = output.getvalue()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp.cleanup()

    def start(self, **kwargs):
        request = chat.DiagnosisRequest(session_id=self.session_id, crop='水稻', symptoms='叶片出现褐色病斑',
            conditions='连续阴雨', medications='尚未用药', **kwargs)
        return chat.start_diagnosis(request, {'id': self.owner_id}, self.db)

    def diagnosis(self):
        return self.storage.create_diagnosis(session_id=self.session_id, user_id=self.owner_id,
            crop='水稻', symptoms=['private symptoms'], images=['private image'],
            status='completed', final_diagnosis='AI original').id

    def review(self, diagnosis_id, version, **kwargs):
        return expert.review_diagnosis(diagnosis_id,
            expert.ReviewRequest(expected_version=version, final_diagnosis='expert conclusion', **kwargs),
            {'id': self.expert_id}, self.db)

    def test_inline_treatment_and_prevention_are_preserved(self):
        result = split_diagnosis_sections('诊断结论：叶片病斑\n防治建议：及时清除病叶\n- 改善通风\n预防建议：合理密植')
        self.assertIn('及时清除病叶', result['treatment_advice'])
        self.assertIn('改善通风', result['treatment_advice'])
        self.assertEqual(result['prevention_advice'], '合理密植')

    def test_evidence_questions_and_all_images_survive_continuation(self):
        image = base64.b64encode(self.png).decode()
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), patch.object(
                chat, 'assess_diagnosis', return_value={'sufficient': False, 'questions': ['病斑形状？']}), patch(
                'app.services.ai.local_image.classify_image', return_value={'success': True, 'disease': 'marker'}) as classify:
            first = self.start(images=[image, image])
        self.assertEqual(classify.call_count, 2)
        restored = chat.get_diagnosis(first['id'], {'id': self.owner_id}, self.db)
        self.assertEqual(restored['questions'], ['病斑形状？'])
        self.assertEqual(restored['status'], 'need_more_info')
        self.assertEqual(restored['round'], 1)
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), patch.object(
                chat, 'assess_diagnosis', return_value={'sufficient': True, 'confidence': 0}) as assess, patch.object(
                chat, 'generate_diagnosis', return_value='final') as generate:
            result = chat.continue_diagnosis(first['id'], chat.MultiTurnRequest(user_response='圆形'),
                {'id': self.owner_id}, self.db)
        for call in (assess.call_args, generate.call_args):
            self.assertEqual(call.kwargs['conditions'], '连续阴雨')
            self.assertEqual(call.kwargs['medications'], '尚未用药')
            self.assertIn('图片2', call.kwargs['image_analysis'])
        self.assertEqual(result['confidence'], 0)
        self.assertEqual(result['questions'], [])

    def test_initial_task_blocks_continuation_and_has_no_inference_transaction(self):
        def assess(**kwargs):
            self.assertFalse(self.db.in_transaction())
            with Session(self.engine) as other:
                diagnosis = other.query(Diagnosis).one()
                with self.assertRaises(HTTPException) as error:
                    chat.continue_diagnosis(diagnosis.id, chat.MultiTurnRequest(skip=True), {'id': self.owner_id}, other)
                self.assertEqual(error.exception.status_code, 409)
            return {'sufficient': True, 'confidence': 0}
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), patch.object(
                chat, 'assess_diagnosis', side_effect=assess), patch.object(chat, 'generate_diagnosis', return_value='report'):
            result = self.start()
        self.assertEqual(result['confidence'], 0)
        self.assertEqual(self.db.query(Message).count(), 1)

    def test_initial_message_failure_rolls_back_result(self):
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), patch.object(
                chat, 'assess_diagnosis', return_value={'sufficient': True}), patch.object(
                chat, 'generate_diagnosis', return_value='report'), patch.object(
                StorageService, 'add_message', side_effect=RuntimeError('injected failure')):
            with self.assertRaises(RuntimeError):
                self.start()
        diagnosis = self.db.query(Diagnosis).one()
        self.assertIsNone(diagnosis.final_diagnosis)
        self.assertIsNone(diagnosis.task_token)
        self.assertEqual(self.db.query(Message).count(), 0)

    def test_late_initial_task_cannot_overwrite_replacement(self):
        def generate(**kwargs):
            with Session(self.engine) as other:
                row = other.query(Diagnosis).one()
                row.task_token = 'replacement'
                row.final_diagnosis = 'new result'
                other.commit()
            return 'stale report'
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), patch.object(
                chat, 'assess_diagnosis', return_value={'sufficient': True}), patch.object(
                chat, 'generate_diagnosis', side_effect=generate):
            with self.assertRaises(HTTPException) as error:
                self.start()
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.db.query(Diagnosis).one().final_diagnosis, 'new result')
        self.assertEqual(self.db.query(Message).count(), 0)

    def test_generation_failure_is_not_completed(self):
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), patch.object(
                chat, 'assess_diagnosis', return_value={'sufficient': True, 'confidence': 0}), patch.object(
                chat, 'generate_diagnosis', return_value=None):
            result = self.start()
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['confidence'], 0)

    def test_stale_review_is_rejected_and_history_and_notification_are_atomic(self):
        diagnosis_id = self.diagnosis()
        self.review(diagnosis_id, 1)
        with self.assertRaises(HTTPException) as error:
            self.review(diagnosis_id, 1)
        self.assertEqual(error.exception.status_code, 409)
        self.review(diagnosis_id, 2)
        logs = self.db.query(SystemLog).filter_by(module='expert').all()
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0].details['before']['final_diagnosis'], 'AI original')
        self.assertEqual(logs[1].details['evidence_version'], 2)
        self.assertEqual(self.db.query(Message).count(), 2)
        self.assertEqual(self.db.query(CaseRecord).count(), 0)

    def test_publication_requires_confirmation_and_excludes_original_evidence(self):
        diagnosis_id = self.diagnosis()
        with self.assertRaises(HTTPException):
            self.review(diagnosis_id, 1, create_case=True)
        result = self.review(diagnosis_id, 1, create_case=True, publication_confirmed=True, public_question='公开问题')
        self.assertEqual(result['case']['question'], '公开问题')
        self.assertEqual(result['case']['images'], [])
        self.assertEqual(result['case']['symptoms'], [])
        self.assertEqual(result['case']['ai_diagnosis'], '')

    def test_whitespace_and_oversized_reviews_are_rejected(self):
        for value in ('   ', 'x' * 12001):
            with self.assertRaises(ValidationError):
                expert.ReviewRequest(expected_version=1, final_diagnosis=value)

    def upload(self, content=None):
        return asyncio.run(files.upload_file(UploadFile(file=io.BytesIO(content or self.png), filename='image.html'),
            '', {'id': self.owner_id}, self.db))

    def test_corrupt_image_rejected_and_quota_prevents_second_write(self):
        with patch.object(files.settings, 'UPLOAD_DIR', self.temp.name), patch.object(files.settings, 'UPLOAD_MAX_FILES_PER_USER', 1):
            with self.assertRaises(HTTPException) as error:
                self.upload(b'\x89PNG\r\n\x1a\n' + b'\0' * 64)
            self.assertEqual(error.exception.status_code, 422)
            self.upload()
            with self.assertRaises(HTTPException) as error:
                self.upload()
            self.assertEqual(error.exception.status_code, 429)
            self.assertEqual(self.db.query(FileMeta).count(), 1)

    def test_private_media_requires_owner_and_public_case_is_accessible(self):
        with patch.object(files.settings, 'UPLOAD_DIR', self.temp.name):
            upload = self.upload()
            for identity in (None, {'id': 'other', 'role': 'user'}):
                with self.assertRaises(HTTPException):
                    files.get_file(upload['filename'], self.db, identity)
            self.assertEqual(files.get_file(upload['filename'], self.db, {'id': self.owner_id}).status_code, 200)
            self.db.add(CaseRecord(id='public', images=[upload['url']], status='published'))
            self.db.commit()
            self.assertEqual(files.get_file(upload['filename'], self.db).status_code, 200)

    def test_stable_source_protection_survives_parent_deletion(self):
        diagnosis_id = self.diagnosis()
        result = self.review(diagnosis_id, 1, create_case=True, publication_confirmed=True, public_question='公开问题')
        self.db.delete(self.db.get(Diagnosis, diagnosis_id))
        self.db.commit()
        with self.assertRaises(HTTPException) as error:
            expert.update_case(result['case']['id'], expert.CaseUpdate(final_result='bypass'), self.db)
        self.assertEqual(error.exception.status_code, 409)
        revised = expert.revise_orphan_case(result['case']['id'], expert.OrphanRevision(
            revision_note='来源删除后补充田间复核', question='公开修订问题', final_result='修订结论'),
            {'id': self.expert_id}, self.db)
        self.assertEqual(revised['case']['final_result'], '修订结论')
        self.assertEqual(revised['case']['status'], 'draft')
        self.assertEqual(revised['case']['review_key'], diagnosis_id)
        self.assertEqual(self.db.query(SystemLog).filter_by(module='expert_case').count(), 1)

    def test_native_worker_timeout_terminates_process_and_releases_capacity(self):
        from app.services.ai import image_worker
        started = time.monotonic()
        with patch.object(chat.settings, 'IMAGE_INFERENCE_TIMEOUT', 1):
            result = bounded_image_inference(time.sleep)(60)
        self.assertIn('超时', result['error'])
        self.assertLess(time.monotonic() - started, 8)
        self.assertFalse(any(p.name == 'agri-image-worker' for p in multiprocessing.active_children()))
        acquired = [image_worker._slots.acquire(blocking=False) for _ in range(2)]
        try:
            self.assertEqual(acquired, [True, True])
        finally:
            for value in acquired:
                if value:
                    image_worker._slots.release()

    def test_image_description_receives_retrieved_evidence(self):
        from types import SimpleNamespace
        def answer(messages, system_prompt):
            self.assertIn('evidence marker', system_prompt)
            return 'supported answer'
        with patch.object(chat, 'cloud_allowed', return_value=False), patch(
                'app.services.ai.image_diagnosis.diagnose_image_integrated', return_value={
                    'success': True, 'crop': '水稻', 'disease': '病害', 'confidence': .5}), patch(
                'app.services.ai.image_diagnosis.summarize_integrated', return_value='summary'), patch.object(
                chat, '_rag_retrieve', return_value=('evidence marker', [], [])), patch.object(
                chat, 'get_provider', return_value=SimpleNamespace(chat=answer)):
            response = chat.vision_analysis(chat.VisionRequest(session_id=self.session_id,
                image_base64=base64.b64encode(self.png).decode()), {'id': self.owner_id}, self.db)
        self.assertIn('supported answer', response['content'])

    def test_upload_frequency_budget_survives_file_deletion(self):
        with patch.object(files.settings, 'UPLOAD_DIR', self.temp.name), patch.object(files.settings, 'UPLOAD_MAX_PER_MINUTE', 1):
            upload = self.upload()
            self.storage.delete_file_meta(upload['file_id'])
            with self.assertRaises(HTTPException) as error:
                self.upload()
            self.assertEqual(error.exception.status_code, 429)

    def test_migration_is_idempotent(self):
        from app import database
        from app.migrations import upgrade
        from sqlalchemy import inspect
        self.db.close()
        with self.engine.begin() as connection:
            for column in ('conditions', 'medications', 'questions', 'round', 'version'):
                connection.exec_driver_sql(f'ALTER TABLE diagnosis DROP COLUMN {column}')
        with patch.object(database, 'engine', self.engine):
            upgrade()
            upgrade()
        columns = {column['name'] for column in inspect(self.engine).get_columns('diagnosis')}
        self.assertTrue({'conditions', 'medications', 'questions', 'round', 'version'}.issubset(columns))
