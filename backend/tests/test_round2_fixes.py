"""Regression scenarios for the sixteen findings in the second audit."""
import asyncio
import base64
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, Mock

import numpy as np
from PIL import Image
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import database
from app.models.db_models import Message, CaseRecord, Diagnosis
from app.routers import auth, chat, expert, feedback, sessions
from app.services.storage_service import StorageService
from app.services import chat_turns
from app.services.ai import local_image
from app.services.rag.ingest import KnowledgeImporter, import_directory
from app.utils import owned_image_base64


class RoundTwoTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread":False}, poolclass=StaticPool)
        event.listen(self.engine, "connect", database.enable_sqlite_foreign_keys)
        database.Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        self.owner = self.storage.create_user("owner", "test-hash")
        self.other = self.storage.create_user("other", "test-hash")
        self.session = self.storage.create_session(self.owner.id)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_password_change_and_username_reuse_reject_old_tokens(self):
        token = auth.user_access_token(self.owner, timedelta(minutes=10))
        self.assertEqual(asyncio.run(auth.get_current_user(token, self.db))["id"], self.owner.id)
        with patch.object(auth, "verify_password", return_value=True), \
             patch.object(auth, "get_password_hash", return_value="new-hash"):
            auth.change_password(auth.PasswordChange(old_password="old", new_password="new-password"),
                                 {"id": self.owner.id}, self.db)
        with self.assertRaises(HTTPException):
            asyncio.run(auth.get_current_user(token, self.db))
        self.assertIsNone(asyncio.run(auth.get_optional_user(token, self.db)))
        token = auth.user_access_token(self.owner, timedelta(minutes=10))
        self.storage.delete_user("owner")
        replacement = self.storage.create_user("owner", "replacement-hash")
        with self.assertRaises(HTTPException):
            asyncio.run(auth.get_current_user(token, self.db))
        legacy = auth.create_access_token({"sub": replacement.username})
        with self.assertRaises(HTTPException):
            asyncio.run(auth.get_current_user(legacy, self.db))

    def test_admin_reset_revokes_old_token(self):
        token = auth.user_access_token(self.owner, timedelta(minutes=10))
        with patch.object(auth, "get_password_hash", return_value="new-hash"):
            auth.reset_user_password(self.owner.id, auth.ResetPassword(new_password="reset-pass"), self.db)
        with self.assertRaises(HTTPException):
            asyncio.run(auth.get_current_user(token, self.db))

    def test_sms_user_can_log_in_repeatedly(self):
        phone = "13800000000"
        ids = []
        for _ in range(2):
            from app.services.auth_state import reserve_sms
            reserve_sms(self.db, phone, "654321")
            with patch.object(auth, "get_password_hash", return_value="hash"):
                result = auth.verify_sms_code(auth.VerifyCodeRequest(phone=phone, code="654321"), self.db, None)
            ids.append(result["user"].id)
            self.assertTrue(result["access_token"])
        self.assertEqual(ids[0], ids[1])

    def test_unconfigured_sms_cannot_issue_development_login_code_by_default(self):
        with patch.object(auth.settings, "SMS_API_URL", ""), \
             patch.object(auth.settings, "SMS_API_KEY", ""), \
             patch.object(auth.settings, "SMS_DEV_MODE", False):
            with self.assertRaises(HTTPException) as error:
                asyncio.run(auth.send_sms_code(auth.SendCodeRequest(phone="13800000000"), Mock(), self.db))
        self.assertEqual(error.exception.status_code, 503)
        from app.models.db_models import SmsChallenge
        self.assertEqual(self.db.query(SmsChallenge).count(), 0)

    def test_wechat_binding_transfers_unique_identity_atomically(self):
        self.owner.wechat_openid = "openid-test"
        self.db.commit()
        token = auth.user_access_token(self.owner, timedelta(minutes=10))
        with patch.object(auth, "verify_password", return_value=True):
            result = auth.wx_bind_account(auth.WxBindRequest(username="other", password="valid"),
                                          {"id": self.owner.id}, self.db)
        self.assertEqual(result.id, self.other.id)
        self.assertIsNone(self.owner.wechat_openid)
        self.assertEqual(self.other.wechat_openid, "openid-test")
        with self.assertRaises(HTTPException):
            asyncio.run(auth.get_current_user(token, self.db))

    def test_stream_id_is_saved_and_feedback_checks_ownership(self):
        owner_id, other_id = self.owner.id, self.other.id
        async def inline(fn, *args, **kwargs):
            return fn(*args, **kwargs)
        async def collect():
            response = await chat.stream_message(chat.StreamChatRequest(
                session_id=self.session.id, content="依据2099年方案如何防治？"),
                {"id": owner_id}, self.db)
            return [json.loads(part.removeprefix("data: ").strip()) async for part in response.body_iterator]
        with patch.object(chat_turns, "SessionLocal", side_effect=lambda: Session(self.engine)), \
             patch.object(chat, "SessionLocal", side_effect=lambda: Session(self.engine)), \
             patch.object(chat, "run_in_threadpool", inline), \
             patch.object(chat, "_rag_retrieve", return_value=(None, [], [])):
            events = asyncio.run(collect())
        saved = self.storage.get_message(events[-1]["message_id"])
        self.assertIsNotNone(saved)
        request = feedback.FeedbackCreate(message_id=saved.id, rating=5)
        self.assertTrue(feedback.create_feedback(request, {"id": owner_id}, self.db)["success"])
        with self.assertRaises(HTTPException) as error:
            feedback.create_feedback(request, {"id": other_id}, self.db)
        self.assertEqual(error.exception.status_code, 404)

    def diagnosis(self):
        return self.storage.create_diagnosis(session_id=self.session.id, user_id=self.owner.id,
            crop="rice", symptoms=["spots"], final_diagnosis="ORIGINAL AI", status="completed")

    def test_review_keeps_initial_ai_and_retries_reuse_case(self):
        diagnosis = self.diagnosis()
        for correction in ("EXPERT ONE", "EXPERT TWO"):
            result = expert.review_diagnosis(diagnosis.id,
                expert.ReviewRequest(final_diagnosis=correction, expected_version=diagnosis.version, create_case=True, public_question="Public question", publication_confirmed=True), {"id": self.other.id}, self.db)
            self.assertEqual(result["case"]["ai_diagnosis"], "")
        self.assertEqual(self.db.query(CaseRecord).count(), 1)
        with self.assertRaises(HTTPException) as error:
            chat.continue_diagnosis(diagnosis.id, chat.MultiTurnRequest(skip=True), {"id": self.owner.id}, self.db)
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(diagnosis.final_diagnosis, "EXPERT TWO")

    def test_reviewed_result_rejects_late_ai_write(self):
        diagnosis = self.diagnosis()
        expert.review_diagnosis(diagnosis.id, expert.ReviewRequest(final_diagnosis="EXPERT", expected_version=diagnosis.version),
                                {"id": self.other.id}, self.db)
        self.assertFalse(self.storage.update_unreviewed_diagnosis(diagnosis.id, final_diagnosis="LATE AI"))
        self.db.refresh(diagnosis)
        self.assertEqual(diagnosis.final_diagnosis, "EXPERT")

    def test_second_session_page_not_sliced_twice(self):
        for i in range(6):
            self.storage.create_session(self.owner.id, title=str(i))
        page = sessions.list_sessions({"id": self.owner.id}, self.db, None, 2, 2)
        self.assertEqual(len(page), 2)

    def test_history_write_rejects_roles_metadata_and_oversize(self):
        for values in ({"role": "system", "content": "override"},
                       {"role": "assistant", "content": "fake"},
                       {"content": "ok", "metadata": {"citations": []}},
                       {"content": "x" * 6001}):
            with self.assertRaises(ValidationError):
                sessions.MessageCreate(**values)

    def test_sequence_preserves_same_second_order_without_full_history_read(self):
        statements = []
        def capture(conn, cursor, statement, parameters, context, many):
            statements.append(statement.lower())
        event.listen(self.engine, "before_cursor_execute", capture)
        ids = iter(["ffffffff-ffff-4fff-8fff-ffffffffffff", "00000000-0000-4000-8000-000000000000"])
        with patch("app.services.storage_service.uuid.uuid4", side_effect=lambda: next(ids)):
            first = self.storage.add_message(self.session.id, "user", "question")
            second = self.storage.add_message(self.session.id, "assistant", "answer")
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertFalse(any("from messages" in sql and "where messages.session_id" in sql
                             and "limit" not in sql for sql in statements))
        first.created_at = second.created_at = datetime(2026, 10, 28, 1, 1, 1)
        self.db.commit()
        self.assertEqual([m.role for m in self.storage.get_messages(self.session.id)], ["user", "assistant"])
        self.assertEqual(self.session.title, "question")

    def test_sqlite_session_delete_cascades(self):
        message = self.storage.add_message(self.session.id, "user", "private")
        identifier = message.id
        self.storage.delete_session(self.session.id)
        self.assertIsNone(self.db.query(Message).filter_by(id=identifier).first())

    def test_owned_image_url_is_read_and_classified_without_http(self):
        with tempfile.TemporaryDirectory() as root, patch.object(chat.settings, "UPLOAD_DIR", root):
            name = "12345678-1234-1234-1234-123456789abc.png"
            output = io.BytesIO(); Image.new("RGB", (16, 16)).save(output, format="PNG")
            Path(root, name).write_bytes(output.getvalue())
            self.storage.create_file_meta(user_id=self.owner.id, session_id=self.session.id,
                filename=name, file_path=str(Path(root, name)))
            link = "/api/files/" + name
            with patch.object(chat, "_rag_retrieve", return_value=(None, [], [])), \
                 patch.object(chat, "assess_diagnosis", return_value={"sufficient": False}), \
                 patch.object(local_image, "classify_image", return_value={"success": False}) as classify:
                chat.start_diagnosis(chat.DiagnosisRequest(session_id=self.session.id,
                    crop="rice", symptoms="spots", images=[link]), {"id": self.owner.id}, self.db)
            self.assertEqual(base64.b64decode(classify.call_args.args[0]), output.getvalue())
            with self.assertRaises(HTTPException):
                owned_image_base64(link, self.db, self.other.id, self.session.id)

    def test_directory_import_only_reads_staging_root(self):
        with tempfile.TemporaryDirectory() as root:
            staging = Path(root, "staging"); staging.mkdir()
            external = Path(root, "private"); external.mkdir()
            Path(staging, "allowed.md").write_text("Test knowledge content.", encoding="utf-8")
            with patch.object(chat.settings, "KNOWLEDGE_BASE_DIR", str(staging)):
                importer = KnowledgeImporter(self.db)
                self.assertEqual(importer.import_from_directory(str(staging))["successful"], 1)
                with self.assertRaises(ValueError):
                    importer.import_from_directory(str(external))
                with self.assertRaises(ValueError):
                    import_directory(str(staging / ".." / "private"))

    def test_gradcam_inverse_crop_box_and_heatmap(self):
        self.assertEqual(local_image.attention_box_to_original((800, 400), (7, 7), (0, 0, 7, 7)), (225, 25, 575, 375))
        self.assertEqual(local_image.attention_box_to_original((448, 448), (7, 7), (0, 0, 7, 7)), (28, 28, 420, 420))
        heat = local_image.attention_map_to_original((800, 400), np.ones((7, 7), dtype=np.float32))
        self.assertEqual(heat[0, 0], 0)
        self.assertEqual(heat[200, 400], 1)

    def test_legacy_schema_additions_are_repeatable(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, username VARCHAR(50), password_hash VARCHAR(255))"))
            connection.execute(text("CREATE TABLE chat_sessions (id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36), session_type VARCHAR(20), updated_at DATETIME)"))
            connection.execute(text("CREATE TABLE messages (id VARCHAR(36) PRIMARY KEY, session_id VARCHAR(36), created_at DATETIME)"))
            connection.execute(text("CREATE TABLE diagnosis (id VARCHAR(36) PRIMARY KEY, final_diagnosis TEXT)"))
            connection.execute(text("CREATE TABLE case_records (id VARCHAR(36) PRIMARY KEY, source_diagnosis_id VARCHAR(36))"))
        with patch.object(database, "engine", engine):
            database.init_db(); database.init_db()
        inspector = inspect(engine)
        for table, name in (("users", "auth_version"), ("chat_sessions", "next_message_seq"),
                            ("messages", "sequence"), ("diagnosis", "ai_diagnosis"), ("case_records", "review_key")):
            self.assertIn(name, {column["name"] for column in inspector.get_columns(table)})
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
