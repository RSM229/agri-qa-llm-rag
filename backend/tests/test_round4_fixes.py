"""Fourth audit: recovery and consistency boundaries."""
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from app.database import Base, enable_sqlite_foreign_keys
from app.models.db_models import CaseRecord, Diagnosis, Knowledge, Message, SystemLog
from app.routers import chat, expert
from app.services.storage_service import StorageService
from app.services.rag import indexer
from app.services.rag.vector_store import LocalVectorStore, active_directory


class RoundFourTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine('sqlite:///' + str(Path(self.temp.name, 'test.db')),
                                    connect_args={'check_same_thread': False})
        event.listen(self.engine, 'connect', enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        self.owner = self.storage.create_user('reader', 'unused')
        self.reviewer = self.storage.create_user('expert', 'unused', role='expert')
        self.session = self.storage.create_session(self.owner.id)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp.cleanup()

    def diagnosis(self, status='in_progress'):
        return self.storage.create_diagnosis(session_id=self.session.id, user_id=self.owner.id,
            crop='水稻', symptoms=['病斑'], status=status, final_diagnosis='initial', confidence=0.1)

    def test_review_updates_existing_case_even_without_create_flag(self):
        diagnosis = self.diagnosis('completed')
        user = {'id': self.reviewer.id}
        expert.review_diagnosis(diagnosis.id, expert.ReviewRequest(final_diagnosis='A', expected_version=diagnosis.version, create_case=True, public_question='Public question', publication_confirmed=True), user, self.db)
        expert.review_diagnosis(diagnosis.id, expert.ReviewRequest(final_diagnosis='B', expected_version=diagnosis.version, create_case=False), user, self.db)
        case = self.db.query(CaseRecord).one()
        self.assertEqual(case.final_result, 'B')
        self.assertEqual(case.ai_diagnosis, '')
        with self.assertRaises(HTTPException) as error:
            expert.update_case(case.id, expert.CaseUpdate(final_result='independent'), self.db)
        self.assertEqual(error.exception.status_code, 409)
        expert.update_case(case.id, expert.CaseUpdate(status='archived'), self.db)
        self.assertEqual(case.status, 'archived')

    def test_completed_retry_reuses_result_without_model_or_new_message(self):
        diagnosis = self.diagnosis('completed')
        self.storage.add_message(self.session.id, 'assistant', 'original report', metadata={
            'diagnosis_id': diagnosis.id, 'citations': [{'source':'source-A'}]})
        with patch.object(chat, '_rag_retrieve') as retrieve, patch.object(chat, 'generate_diagnosis') as generate:
            for _ in range(2):
                response = chat.continue_diagnosis(diagnosis.id, chat.MultiTurnRequest(skip=True), {'id':self.owner.id}, self.db)
                self.assertEqual(response['diagnosis'], 'original report')
                self.assertEqual(response['citations'], [{'source':'source-A'}])
        retrieve.assert_not_called()
        generate.assert_not_called()
        self.assertEqual(self.db.query(Message).count(), 1)

    def test_round_limit_ends_inconclusive_without_generation(self):
        # 追问达到上限且仍判定不足：不生成结果，返回 inconclusive（安全兜底）。
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), \
             patch.object(chat, 'assess_diagnosis', return_value={'sufficient':False}), \
             patch.object(chat, 'generate_diagnosis') as generate, \
             patch.object(chat.settings, 'DIAGNOSIS_MAX_ROUNDS', 2):
            diagnosis = self.diagnosis()
            response = chat.continue_diagnosis(diagnosis.id, chat.MultiTurnRequest(user_response='不知道'), {'id':self.owner.id}, self.db)
            self.assertEqual(response['status'], 'inconclusive')
            self.assertIn('无法确定', response['final_diagnosis'])
            self.assertEqual(self.storage.get_diagnosis(diagnosis.id).status, 'inconclusive')
        generate.assert_not_called()

    def test_skip_generates_best_effort_diagnosis(self):
        # 用户主动跳过追问：直接做 best-effort 综合诊断，而非硬编码返回「信息不足」。
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), \
             patch.object(chat, 'assess_diagnosis') as assess, \
             patch.object(chat, 'generate_diagnosis', return_value='综合诊断：疑似稻瘟病\n防治建议：及时清除病叶。\n预防措施：合理密植。') as generate, \
             patch.object(chat.settings, 'DIAGNOSIS_MAX_ROUNDS', 2):
            diagnosis = self.diagnosis()
            response = chat.continue_diagnosis(diagnosis.id, chat.MultiTurnRequest(skip=True), {'id':self.owner.id}, self.db)
            assess.assert_not_called()      # 跳过时不再调用评估模型
            generate.assert_called_once()   # 直接做 best-effort 生成
            self.assertEqual(response['status'], 'completed')
            self.assertIn('稻瘟病', response['final_diagnosis'])

    def test_message_failure_rolls_back_result_and_symptoms(self):
        diagnosis = self.diagnosis()
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), \
             patch.object(chat, 'assess_diagnosis', return_value={'sufficient':True}), \
             patch.object(chat, 'generate_diagnosis', return_value='new result'), \
             patch.object(StorageService, 'add_message', side_effect=RuntimeError('write failed')):
            with self.assertRaises(RuntimeError):
                chat.continue_diagnosis(diagnosis.id, chat.MultiTurnRequest(user_response='new symptom'), {'id':self.owner.id}, self.db)
        self.db.refresh(diagnosis)
        self.assertEqual(diagnosis.status, 'in_progress')
        self.assertEqual(diagnosis.symptoms, ['病斑'])
        self.assertEqual(diagnosis.final_diagnosis, 'initial')

    def test_concurrent_retries_commit_one_result(self):
        diagnosis = self.diagnosis()
        diagnosis_id, owner_id, session_id = diagnosis.id, self.owner.id, self.session.id
        self.db.rollback()
        entered, release = threading.Event(), threading.Event()
        def generate(**kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return 'one result'
        def request():
            with Session(self.engine) as db:
                return chat.continue_diagnosis(diagnosis_id, chat.MultiTurnRequest(user_response='details'), {'id':owner_id}, db)
        with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), \
             patch.object(chat, 'assess_diagnosis', return_value={'sufficient':True}), \
             patch.object(chat, 'generate_diagnosis', side_effect=generate) as model:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(request)
                self.assertTrue(entered.wait(5))
                second = pool.submit(request)
                try:
                    with self.assertRaises(HTTPException) as busy:
                        second.result(timeout=10)
                    self.assertEqual(busy.exception.status_code, 409)
                finally:
                    release.set()
                result = first.result(timeout=10)
                self.assertEqual(result['diagnosis'], request()['diagnosis'])
            self.assertEqual(model.call_count, 1)
        self.db.rollback()
        self.assertEqual(self.db.query(Message).filter_by(session_id=session_id).count(), 1)

    def test_delete_expert_preserves_review_and_authored_knowledge(self):
        diagnosis = self.diagnosis('completed')
        expert.review_diagnosis(diagnosis.id, expert.ReviewRequest(final_diagnosis='review', expected_version=diagnosis.version, create_case=True, public_question='Public question', publication_confirmed=True), {'id':self.reviewer.id}, self.db)
        item = self.storage.create_knowledge(title='knowledge', content='keep', category='disease', created_by=self.reviewer.id)
        identifier = self.reviewer.id
        self.assertTrue(self.storage.delete_user('expert'))
        self.db.refresh(diagnosis)
        self.db.refresh(item)
        self.assertTrue(diagnosis.expert_reviewed)
        self.assertIsNone(diagnosis.expert_id)
        self.assertEqual(diagnosis.final_diagnosis, 'review')
        self.assertEqual(self.db.query(CaseRecord).count(), 1)
        self.assertIsNone(item.created_by)
        audit = self.db.query(SystemLog).filter_by(module='auth').one()
        self.assertEqual(audit.details['deleted_user_id'], identifier)


class IndexRecoveryTests(unittest.TestCase):
    def test_failed_rebuild_keeps_old_generation_and_success_publishes_new(self):
        class Model:
            fail = True
            def __init__(self, *args): pass
            def encode(self, texts, **kwargs):
                if self.fail: raise RuntimeError('embedding failed')
                return np.asarray([[1., 0.] for _ in texts])
        with tempfile.TemporaryDirectory() as folder:
            store = LocalVectorStore(folder, 'audit')
            store.add(['old'], ['old content'], [{}], [[1., 0.]])
            docs = [{'id':'new', 'text':'new content', 'metadata':{}}]
            with patch.object(indexer, 'SentenceTransformer', Model), \
                 patch.object(indexer, 'load_knowledge_docs', return_value=docs), \
                 patch.object(indexer, 'load_structured_knowledge', return_value=[]):
                with self.assertRaises(RuntimeError):
                    indexer.build_index(folder, folder, 'audit', True, database_docs=[], structured_dirs=[])
                self.assertEqual(LocalVectorStore(folder, 'audit')._docs[0]['id'], 'old')
                Model.fail = False
                self.assertEqual(indexer.build_index(folder, folder, 'audit', True, database_docs=[], structured_dirs=[]), 1)
                published = active_directory(folder)
                self.assertNotEqual(published, folder)
                self.assertEqual(LocalVectorStore(folder, 'audit')._docs[0]['id'], 'new')
                Model.fail = True
                with self.assertRaises(RuntimeError):
                    indexer.build_index(folder, folder, 'audit', True, database_docs=[], structured_dirs=[])
                self.assertEqual(active_directory(folder), published)
                self.assertEqual(LocalVectorStore(folder, 'audit')._docs[0]['id'], 'new')
