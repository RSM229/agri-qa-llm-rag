"""Regression coverage for the G-001–G-015 audit, with isolated SQLite databases."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from fastapi import HTTPException
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from app import database
from app.config import Settings
from app.models.db_models import Base, Favorite, KnowledgeVersion, User, Diagnosis, FileMeta, FileCleanup
from app.routers import chat, files
from app.services.storage_service import StorageService


class GlobalFixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + str(Path(self.tmp.name) / "test.db"))
        event.listen(self.engine, "connect", database.enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        user = self.storage.create_user("audit", "unused")
        self.user_id = user.id
        self.session_id = self.storage.create_session(user.id).id
        self.db.close()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmp.cleanup()

    def test_credentials_fail_closed(self):
        for secret in ("", "short", "your-secret-key-change-in-production", "your-super-secret-key-change-in-production"):
            with self.assertRaises(ValueError):
                Settings(_env_file=None, SECRET_KEY=secret, USE_MYSQL=False)
        # 2026-10-30 起应用侧统一使用 root，但必须显式开启 MYSQL_ALLOW_ROOT，
        # 默认配置下仍拒绝 root（避免误配直接放开最小权限）。
        with self.assertRaises(ValueError):
            Settings(_env_file=None, SECRET_KEY="a" * 48, USE_MYSQL=True, MYSQL_USER="root",
                     MYSQL_PASSWORD="unique-password", MYSQL_ALLOW_ROOT=False)
        allowed = Settings(_env_file=None, SECRET_KEY="a" * 48, USE_MYSQL=True, MYSQL_USER="root",
                           MYSQL_PASSWORD="unique-password", MYSQL_ALLOW_ROOT=True)
        self.assertEqual(allowed.MYSQL_USER, "root")
        with self.assertRaises(ValueError):
            Settings(_env_file=None, SECRET_KEY="a" * 48, USE_MYSQL=True, MYSQL_USER="business", MYSQL_PASSWORD="root123")

    def test_mysql_url_preserves_special_characters(self):
        with patch.object(database.settings, "MYSQL_PASSWORD", "p@ss:/?#%word"), patch.object(database, "create_engine") as make:
            database._make_mysql_engine()
        self.assertEqual(make.call_args.args[0].password, "p@ss:/?#%word")
        self.assertTrue(make.call_args.kwargs["pool_pre_ping"])

    def test_versioned_migration_repeated_run(self):
        from app.migrations import upgrade
        with patch.object(database, "engine", self.engine):
            upgrade()
            upgrade()
        with self.engine.connect() as conn:
            versions = list(conn.execute(text("SELECT version FROM schema_migrations")).scalars())
            self.assertTrue({'001_legacy','002_integrity','003_query_indexes','004_auth_state'}.issubset(versions))
            self.assertEqual(len(versions),len(set(versions)))

    def test_favorites_unique_and_idempotent(self):
        first = self.storage.create_favorite(user_id=self.user_id, item_type="message", item_id="same")
        first_id = first.id
        again = self.storage.create_favorite(user_id=self.user_id, item_type="message", item_id="same")
        self.assertEqual(again.id, first_id)
        self.assertEqual(self.db.query(Favorite).count(), 1)

    def test_stale_knowledge_edit_rejected_without_extra_snapshot(self):
        k = self.storage.create_knowledge(title="one", content="v1", category="crop")
        self.storage.update_knowledge(k.id, expected_version=1, content="v2")
        with self.assertRaises(HTTPException) as conflict:
            self.storage.update_knowledge(k.id, expected_version=1, content="lost update")
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertEqual(self.storage.get_knowledge(k.id).content, "v2")
        self.assertEqual(self.db.query(KnowledgeVersion).count(), 1)

    def test_json_defaults_do_not_share_references(self):
        a = User(id="a", username="a", password_hash="x")
        b = User(id="b", username="b", password_hash="x")
        self.db.add_all([a, b])
        self.db.flush()  # Check defaults before refresh / JSON deserialization.
        a.crops.append("rice")
        self.assertEqual(b.crops, [])
        self.assertIsNot(a.crops, b.crops)

    def test_chat_releases_connection_before_inference(self):
        def answer(*args, **kwargs):
            self.assertFalse(self.db.in_transaction())
            return "answer"
        with patch.object(chat, "_rag_retrieve", return_value=(None, [], [])), patch.object(chat, "get_provider", return_value=SimpleNamespace(chat=answer)):
            result = chat._send_message(chat.ChatMessage(session_id=self.session_id, content="hello"), {"id": self.user_id}, self.db)
        self.assertEqual(result["content"], "answer")

    def test_db_save_failure_does_not_trigger_second_save(self):
        calls = []
        original = StorageService.add_message
        def save(storage, *args, **kwargs):
            calls.append(args[1])
            if args[1] == "assistant":
                raise OperationalError("insert", {}, RuntimeError("db lost"))
            return original(storage, *args, **kwargs)
        with patch.object(chat, "_rag_retrieve", return_value=(None, [], [])), patch.object(chat, "get_provider", return_value=SimpleNamespace(chat=lambda *a, **k: "answer")), patch.object(StorageService, "add_message", save):
            with self.assertRaises(HTTPException) as error:
                chat._send_message(chat.ChatMessage(session_id=self.session_id, content="hello"), {"id": self.user_id}, self.db)
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(calls, ["user", "assistant"])

    def test_stream_uses_independent_session_after_dependency_close(self):
        async def upstream(*args, **kwargs):
            self.assertFalse(self.db.in_transaction())
            yield {"type": "message", "content": "answer"}
            yield {"type": "done"}
        async def run():
            response = await chat._stream_message(chat.StreamChatRequest(session_id=self.session_id, content="hello", use_rag=False), {"id": self.user_id}, self.db)
            self.db.close()  # FastAPI 0.109 dependency teardown precedes body iteration.
            return [event async for event in response.body_iterator]
        with patch.object(chat, "SessionLocal", side_effect=lambda: Session(self.engine)), patch.object(chat, "stream_chat", upstream):
            events = asyncio.run(run())
        self.assertIn('"type": "done"', events[-1])
        self.assertEqual([m.content for m in self.storage.get_messages(self.session_id)], ["hello", "answer"])

    def test_deleted_metadata_revokes_link_and_cleanup_retries(self):
        path = Path(self.tmp.name) / "image.png"
        path.write_bytes(b"image")
        self.storage.create_file_meta(user_id=self.user_id, session_id=self.session_id, filename=path.name, file_path=str(path))
        with patch.object(files.settings, "UPLOAD_DIR", self.tmp.name), patch.object(Path, "unlink", side_effect=PermissionError):
            self.storage.delete_session(self.session_id)
            with self.assertRaises(HTTPException) as error:
                files.get_file(path.name, self.db)
            self.assertEqual(error.exception.status_code, 404)
            self.assertTrue(path.exists())
            self.assertEqual(self.db.query(FileCleanup).count(), 1)
        with patch.object(files.settings, "UPLOAD_DIR", self.tmp.name):
            self.storage.retry_file_cleanup()
        self.assertFalse(path.exists())
        self.assertEqual(self.db.query(FileCleanup).count(), 0)

    def test_continue_inference_has_no_transaction_and_rejects_stale_token(self):
        d = self.storage.create_diagnosis(session_id=self.session_id, user_id=self.user_id,
            crop="rice", symptoms=["spots"], status="pending")
        diagnosis_id = d.id
        def assess(**kwargs):
            self.assertFalse(self.db.in_transaction())
            with Session(self.engine) as other:
                row = other.get(Diagnosis, diagnosis_id)
                row.expert_reviewed = True
                row.status = "reviewed"
                row.final_diagnosis = "expert"
                row.task_token = None
                other.commit()
            return {"sufficient": True, "confidence": .8}
        with patch.object(chat, "_rag_retrieve", return_value=(None, [], [])), patch.object(chat, "assess_diagnosis", assess), patch.object(chat, "generate_diagnosis", return_value="stale AI"):
            with self.assertRaises(HTTPException) as error:
                chat.continue_diagnosis(diagnosis_id, chat.MultiTurnRequest(user_response="more"), {"id": self.user_id}, self.db)
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.db.get(Diagnosis, diagnosis_id).final_diagnosis, "expert")

    def test_list_query_plans_use_composite_indexes(self):
        with self.engine.connect() as conn:
            for query, index in (
                ("SELECT * FROM chat_sessions WHERE user_id='u' ORDER BY updated_at DESC, id DESC LIMIT 20", "ix_sessions_user_updated"),
                ("SELECT * FROM favorites WHERE user_id='u' AND item_type='message' ORDER BY created_at DESC LIMIT 20", "ix_favorites_user_type_created"),
                ("SELECT * FROM messages WHERE session_id='s' ORDER BY coalesce(sequence,0), created_at, id LIMIT 8", "ix_messages_session_sequence"),
            ):
                plan = str(conn.execute(text("EXPLAIN QUERY PLAN " + query)).all())
                self.assertIn(index, plan)


    def test_legacy_migration_preserves_duplicate_rows_and_can_retry(self):
        from app.migrations import upgrade
        self.db.close()
        with self.engine.begin() as connection:
            connection.execute(text("DROP TABLE favorites"))
            connection.execute(text("CREATE TABLE favorites (id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36), item_type VARCHAR(20), item_id VARCHAR(36), created_at DATETIME)"))
            connection.execute(text("INSERT INTO favorites(id,user_id,item_type,item_id) VALUES ('1','u','message','m'), ('2','u','message','m')"))
        with patch.object(database, "engine", self.engine):
            with self.assertRaisesRegex(RuntimeError, "duplicate rows"):
                upgrade()
            with self.engine.begin() as connection:
                self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM favorites")).scalar(), 2)
                connection.execute(text("DELETE FROM favorites WHERE id='2'"))
            upgrade()
            upgrade()
        with self.engine.begin() as connection:
            with self.assertRaises(IntegrityError):
                connection.execute(text("INSERT INTO favorites(id,user_id,item_type,item_id) VALUES ('3','u','message','m')"))

    def test_health_public_minimal_admin_details_and_live_dependency_failure(self):
        from app import main
        from app.migrations import upgrade
        import httpx
        with patch.object(database, "engine", self.engine):
            upgrade()
        async def public_requests():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                self.assertEqual((await client.get("/api/health")).json(), {"status": "ok"})
                self.assertEqual((await client.get("/api/health/details")).status_code, 401)
        asyncio.run(public_requests())
        fake_client = MagicMock()
        response = fake_client.__enter__.return_value.get.return_value
        response.json.return_value = {"models": [{"name": main.settings.OLLAMA_DEFAULT_MODEL}]}
        with patch.object(main, "engine", self.engine), patch.object(main.settings, "RAG_ENABLED", False), patch("httpx.Client", return_value=fake_client):
            self.assertEqual(main.readiness(), {"status": "ready"})
            response.raise_for_status.side_effect = RuntimeError("internal secret error")
            failure = main.readiness()
            self.assertEqual(failure.status_code, 503)
            self.assertNotIn(b"secret", failure.body)
            self.assertEqual(main.liveness(), {"status": "ok"})
        with patch.object(main, "_health_cache", []), patch.object(main, "_health_details", return_value={"status": "details"}) as details:
            main.health_check()
            main.health_check()
            self.assertEqual(details.call_count, 1)


    def test_stream_database_failure_is_not_saved_twice(self):
        calls = []
        original = StorageService.add_message
        def save(storage, *args, **kwargs):
            calls.append(args[1])
            if args[1] == "assistant":
                raise OperationalError("insert", {}, RuntimeError("db lost"))
            return original(storage, *args, **kwargs)
        async def upstream(*args, **kwargs):
            yield {"type": "message", "content": "answer"}
            yield {"type": "done"}
        async def run():
            response = await chat._stream_message(chat.StreamChatRequest(session_id=self.session_id, content="hello", use_rag=False), {"id": self.user_id}, self.db)
            self.db.close()
            return [event async for event in response.body_iterator]
        with patch.object(chat, "SessionLocal", side_effect=lambda: Session(self.engine)), patch.object(chat, "stream_chat", upstream), patch.object(StorageService, "add_message", save):
            events = asyncio.run(run())
        self.assertIn('"type": "error"', events[-1])
        self.assertEqual(calls, ["user", "assistant"])

    def test_expired_diagnosis_task_can_be_reclaimed(self):
        from datetime import datetime, timedelta
        d = self.storage.create_diagnosis(session_id=self.session_id, user_id=self.user_id,
            crop="rice", symptoms=["spots"], status="in_progress",
            task_token="dead-worker", task_started_at=datetime.utcnow() - timedelta(minutes=31))
        identifier = d.id
        with patch.object(chat, "_rag_retrieve", return_value=(None, [], [])), patch.object(chat, "assess_diagnosis", return_value={"sufficient": False}), patch.object(chat.settings, "DIAGNOSIS_MAX_ROUNDS", 0):
            result = chat.continue_diagnosis(identifier, chat.MultiTurnRequest(user_response="details"), {"id": self.user_id}, self.db)
        self.assertEqual(result["status"], "need_more_info")
        self.db.refresh(d)
        self.assertIsNone(d.task_token)
        self.assertEqual(d.symptoms, ["spots", "details"])
