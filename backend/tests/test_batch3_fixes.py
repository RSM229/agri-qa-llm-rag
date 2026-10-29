"""Batch 3 regressions using an isolated database and simulated providers."""
import asyncio
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException
from app.database import Base, enable_sqlite_foreign_keys
from app.models.db_models import ChatTurn, Message
from app.services import chat_turns
from app.services.storage_service import StorageService
from app.routers import chat, sessions

class BatchThreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + str(Path(self.tmp.name)/"test.db"), connect_args={"check_same_thread": False})
        event.listen(self.engine, "connect", enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine)
        self.db = self.factory()
        storage = StorageService(self.db)
        user = storage.create_user("batch3", "unused-hash")
        self.user = {"id": user.id, "role": "user"}
        self.sid = storage.create_session(user.id).id
        self.patches = [patch.object(chat_turns, "SessionLocal", self.factory), patch.object(chat, "SessionLocal", self.factory)]
        for item in self.patches: item.start()
    def tearDown(self):
        for item in self.patches: item.stop()
        self.db.close(); self.engine.dispose(); self.tmp.cleanup()
    def request(self, **extra):
        return chat.StreamChatRequest(session_id=self.sid, content="hello", request_id=str(uuid.uuid4()), use_rag=False, **extra)
    def test_duplicate_completed_request_reuses_result_and_rejects_changed_content(self):
        request = self.request()
        token, _ = chat_turns.claim(request, self.user)
        result = {"success": True, "content": "answer", "message_id": "m"}
        chat_turns.finish(self.sid, token, result)
        self.assertEqual(chat_turns.claim(request, self.user), (None, result))
        request.content = "changed"
        with self.assertRaises(HTTPException) as error: chat_turns.claim(request, self.user)
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.db.query(ChatTurn).count(), 1)
    def test_concurrent_turn_and_delete_are_rejected_until_release(self):
        token, _ = chat_turns.claim(self.request(), self.user)
        with self.assertRaises(HTTPException): chat_turns.claim(self.request(), self.user)
        with self.assertRaises(HTTPException): StorageService(self.db).delete_session(self.sid)
        chat_turns.finish(self.sid, token)
        self.assertTrue(StorageService(self.db).delete_session(self.sid))
    def test_user_cannot_hold_generations_in_multiple_sessions(self):
        token, _ = chat_turns.claim(self.request(), self.user)
        other = StorageService(self.db).create_session(self.user["id"]).id
        request = self.request(); request.session_id = other
        with self.assertRaises(HTTPException) as error: chat_turns.claim(request, self.user)
        self.assertEqual(error.exception.status_code, 429)
        chat_turns.finish(self.sid, token)
        self.assertIsNotNone(chat_turns.claim(request, self.user)[0])
    def test_stream_retry_does_not_regenerate_or_duplicate_messages(self):
        calls = []
        async def provider(*args, **kwargs):
            calls.append(kwargs)
            yield {"type": "message", "content": "answer"}
            yield {"type": "done"}
        async def run():
            request = self.request(max_tokens=8192)
            with patch.object(chat, "stream_chat", provider), patch.object(chat, "evidence_reply", return_value=None):
                first = await chat.stream_message(request, self.user, self.db)
                events = [x async for x in first.body_iterator]
                second = await chat.stream_message(request, self.user, self.db)
                replay = [x async for x in second.body_iterator]
            self.assertIn('"type": "done"', events[-1])
            self.assertIn('"type": "done"', replay[-1])
            self.assertEqual(len(calls), 1)
            self.assertLessEqual(calls[0]["max_tokens"], chat.settings.CHAT_USER_MAX_TOKENS)
            self.assertEqual(self.db.query(Message).count(), 2)
        asyncio.run(run())
    def test_empty_stream_is_error_and_never_completed(self):
        async def provider(*args, **kwargs): yield {"type": "done"}
        async def run():
            with patch.object(chat, "stream_chat", provider), patch.object(chat, "evidence_reply", return_value=None):
                response = await chat.stream_message(self.request(), self.user, self.db)
                events = [x async for x in response.body_iterator]
            self.assertFalse(any('"type": "done"' in x for x in events))
            self.assertIn('"type": "error"', events[-1])
            self.assertEqual(self.db.query(ChatTurn).one().status, "interrupted")
        asyncio.run(run())
    def test_deadline_cancels_and_closes_waiting_provider(self):
        closed = []
        async def provider():
            try: await asyncio.Event().wait(); yield {}
            finally: closed.append(True)
        async def run():
            with patch.object(chat.settings, "CHAT_TOTAL_TIMEOUT", 0.02):
                with self.assertRaises(TimeoutError):
                    async for _ in chat._timed_chunks(provider()): pass
            self.assertEqual(closed, [True])
        asyncio.run(run())
    def test_cursor_pages_do_not_drop_or_repeat_messages(self):
        storage = StorageService(self.db)
        for i in range(5): storage.add_message(self.sid, "user", str(i))
        newest = storage.get_messages(self.sid, limit=3)
        older = storage.get_messages(self.sid, limit=3, before_sequence=newest[0].sequence)
        self.assertEqual([m.content for m in older + newest], [str(i) for i in range(5)])
    def test_unknown_model_rejected_before_writing(self):
        async def run():
            with self.assertRaises(HTTPException) as error:
                await chat.stream_message(self.request(model="unapproved-huge-model"), self.user, self.db)
            self.assertEqual(error.exception.status_code, 403)
            self.assertEqual(self.db.query(Message).count(), 0)
        asyncio.run(run())

    def test_stale_generation_cannot_write_after_lease_is_reclaimed(self):
        from datetime import datetime, timedelta
        from app.models.db_models import ChatSession
        old, _ = chat_turns.claim(self.request(), self.user)
        self.db.query(ChatSession).filter_by(id=self.sid).update({ChatSession.generation_started_at: datetime.utcnow()-timedelta(minutes=31)})
        self.db.commit()
        new, _ = chat_turns.claim(self.request(), self.user)
        with self.assertRaises(ValueError):
            StorageService(self.db).add_message(self.sid, "assistant", "stale", generation_token=old)
        chat_turns.finish(self.sid, old)
        saved = StorageService(self.db).add_message(self.sid, "assistant", "current", generation_token=new)
        self.assertEqual(saved.content, "current")
    def test_cancelled_stream_closes_upstream_and_releases_lease(self):
        closed = []
        started = asyncio.Event()
        async def provider(*args, **kwargs):
            try:
                started.set()
                yield {"type": "message", "content": "partial"}
                await asyncio.Event().wait()
            finally: closed.append(True)
        async def run():
            with patch.object(chat, "stream_chat", provider), patch.object(chat, "evidence_reply", return_value=None):
                response = await chat.stream_message(self.request(), self.user, self.db)
                async def consume():
                    async for _ in response.body_iterator: pass
                task = asyncio.create_task(consume())
                await asyncio.wait_for(started.wait(), 2)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError): await task
            self.assertEqual(closed, [True])
            self.assertEqual(self.db.query(ChatTurn).one().status, "interrupted")
            record = self.db.query(Message).filter_by(role="assistant").one()
            self.assertTrue(record.meta["interrupted"])
            self.assertIsNotNone(chat_turns.claim(self.request(), self.user)[0])
        asyncio.run(run())

    def test_anonymous_slow_body_does_not_take_inference_slot(self):
        from app.services.inference_guard import InferenceGuardMiddleware
        async def run():
            waiting = asyncio.Event()
            async def app(*args): self.fail("slow body should not reach application")
            guard = InferenceGuardMiddleware(app, 1, 100, 100)
            async def receive():
                waiting.set()
                await asyncio.Event().wait()
            async def send(message): pass
            task = asyncio.create_task(guard({"type":"http", "method":"POST", "path":"/api/chat", "headers":[]}, receive, send))
            await waiting.wait()
            self.assertTrue(guard.slots.acquire(blocking=False))
            guard.slots.release()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
        asyncio.run(run())
    def test_generation_deadline_also_covers_preparation(self):
        async def prepare(*args):
            await asyncio.Event().wait()
        async def run():
            with patch.object(chat, "_stream_message", prepare), patch.object(chat.settings, "CHAT_TOTAL_TIMEOUT", 0.02):
                response = await chat.stream_message(self.request(), self.user, self.db)
                events = [item async for item in response.body_iterator]
            self.assertTrue(any('"type": "error"' in item for item in events))
            self.assertFalse(any('"type": "done"' in item for item in events))
            self.assertEqual(self.db.query(ChatTurn).one().status, "interrupted")
        asyncio.run(run())
    def test_migration_backfills_legacy_sequences_and_is_repeatable(self):
        from app import database, migrations
        storage = StorageService(self.db)
        for i in range(3): storage.add_message(self.sid, "user", str(i))
        self.db.query(Message).update({Message.sequence: None}); self.db.commit()
        with patch.object(database, "engine", self.engine):
            migrations.upgrade()
            migrations.upgrade()
        self.db.expire_all()
        rows = storage.get_messages(self.sid)
        self.assertEqual([m.sequence for m in rows], [1, 2, 3])
        self.assertEqual(storage.add_message(self.sid, "user", "next").sequence, 4)

    def test_heartbeat_wait_does_not_restart_upstream(self):
        starts = []
        async def provider():
            starts.append(True)
            await asyncio.sleep(0.02)
            yield {"type": "message", "content": "answer"}
            yield {"type": "done"}
        async def run():
            original = asyncio.wait
            async def fast_wait(tasks, timeout): return await original(tasks, timeout=min(timeout, 0.001))
            with patch.object(chat.asyncio, "wait", fast_wait):
                chunks = [part async for part in chat._timed_chunks(provider())]
            self.assertEqual(starts, [True])
            self.assertTrue(any(part["type"] == "heartbeat" for part in chunks))
            self.assertEqual(chunks[-1]["type"], "done")
        asyncio.run(run())
