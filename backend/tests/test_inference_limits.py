import asyncio
import base64
import io
import threading
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
import httpx
from PIL import Image
from pydantic import ValidationError

from app.routers import chat
from app.services.inference_guard import InferenceGuardMiddleware


def image_data(size=(16, 16)):
    output = io.BytesIO()
    Image.new("RGB", size).save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


class InputLimitTests(unittest.TestCase):
    def test_text_and_generation_limits(self):
        for partial in ({"content": "x" * 6001}, {"max_tokens": -1},
                        {"max_tokens": 8193}, {"temperature": float("nan")},
                        {"temperature": 3}):
            with self.subTest(partial=partial), self.assertRaises(ValidationError):
                chat.StreamChatRequest(**({"session_id": "s", "content": "question"} | partial))

    def test_real_image_accepted_but_invalid_and_large_images_rejected(self):
        self.assertTrue(chat.VisionRequest(session_id="s", image_base64=image_data()))
        for invalid in ("not-base64", base64.b64encode(b"not an image").decode()):
            with self.assertRaises(ValidationError):
                chat.VisionRequest(session_id="s", image_base64=invalid)
        with patch.object(chat.settings, "MAX_FILE_SIZE", 8), self.assertRaises(ValidationError):
            chat.VisionRequest(session_id="s", image_base64=image_data())
        with patch.object(chat.settings, "MAX_IMAGE_PIXELS", 20), self.assertRaises(ValidationError):
            chat.VisionRequest(session_id="s", image_base64=image_data())

    def test_diagnosis_image_count_is_bounded(self):
        with self.assertRaises(ValidationError):
            chat.DiagnosisRequest(session_id="s", crop="rice", symptoms="spots", images=[image_data()] * 6)

    def test_existing_image_only_and_miniprogram_upload_inputs_remain_valid(self):
        self.assertTrue(chat.DiagnosisRequest(session_id="s", crop="rice", symptoms="", images=[image_data()]))
        self.assertTrue(chat.DiagnosisRequest(session_id="s", crop="rice", symptoms="spots",
            images=["/api/files/12345678-1234-1234-1234-123456789abc.png"]))
        with self.assertRaises(ValidationError):
            chat.DiagnosisRequest(session_id="s", crop="rice", symptoms="")
        with self.assertRaises(ValidationError):
            chat.DiagnosisRequest(session_id="s", crop="rice", symptoms="spots", images=["https://example.com/x.png"])


class GuardTests(unittest.TestCase):
    def test_stream_keeps_slot_and_cancel_releases_it(self):
        async def scenario():
            entered, finish = asyncio.Event(), asyncio.Event()

            async def app(scope, receive, send):
                await receive()
                try:
                    scope["acquire_inference"]()
                except HTTPException as exc:
                    from starlette.responses import JSONResponse
                    return await JSONResponse({"detail": exc.detail}, exc.status_code, headers=exc.headers)(scope, receive, send)
                await send({"type": "http.response.start", "status": 200, "headers": []})
                entered.set()
                await finish.wait()  # SSE已经发出响应头，但推理未结束。
                await send({"type": "http.response.body", "body": b"done"})

            guard = InferenceGuardMiddleware(app, 1, 100, 100)
            scope = {"type": "http", "method": "POST", "path": "/api/chat/stream", "headers": []}

            async def request():
                messages = []

                async def receive():
                    return {"type": "http.request", "body": b"{}"}

                async def send(message):
                    messages.append(message)

                await guard(dict(scope), receive, send)
                return messages

            task = asyncio.create_task(request())
            await asyncio.wait_for(entered.wait(), 2)
            second = await request()
            self.assertEqual(second[0]["status"], 503)
            self.assertIn((b"retry-after", b"2"), second[0]["headers"])
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            finish.set()
            third = await request()
            self.assertEqual(third[0]["status"], 200)
        asyncio.run(scenario())

    def test_chunked_and_declared_oversize_do_not_enter_app(self):
        async def scenario():
            called = Mock()

            async def app(*args):
                called()

            guard = InferenceGuardMiddleware(app, 1, 5, 5)
            for headers in ([], [(b"content-length", b"100")]):
                messages = []
                chunks = iter([{"type": "http.request", "body": b"123", "more_body": True},
                               {"type": "http.request", "body": b"456"}])

                async def receive():
                    return next(chunks)

                async def send(message):
                    messages.append(message)

                await guard({"type": "http", "method": "POST", "path": "/api/chat/vision",
                             "headers": headers}, receive, send)
                self.assertEqual(messages[0]["status"], 413)
            called.assert_not_called()
        asyncio.run(scenario())

    def test_exception_releases_slot_and_health_bypasses_gate(self):
        async def scenario():
            async def app(scope, receive, send):
                raise RuntimeError("model failed")
            guard = InferenceGuardMiddleware(app, 1, 5, 5)

            async def receive():
                return {"type": "http.request", "body": b""}

            async def send(message):
                self.fail("request incorrectly rejected instead of entering app")

            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    await guard({"type": "http", "method": "POST", "path": "/api/chat"}, receive, send)
            guard.slots.acquire()
            try:
                with self.assertRaises(RuntimeError):
                    await guard({"type": "http", "method": "GET", "path": "/api/health"}, receive, send)
            finally:
                guard.slots.release()
        asyncio.run(scenario())

    def test_slow_upload_times_out_without_leaking_capacity(self):
        async def scenario():
            async def app(*args):
                self.fail("timed out upload must not enter app")
            guard = InferenceGuardMiddleware(app, 1, 5, 5, upload_timeout=0.01)
            messages = []

            async def receive():
                await asyncio.Event().wait()

            async def send(message):
                messages.append(message)

            await guard({"type": "http", "method": "POST", "path": "/api/chat"}, receive, send)
            self.assertEqual(messages[0]["status"], 408)
            self.assertTrue(guard.slots.acquire(blocking=False))
            guard.slots.release()
        asyncio.run(scenario())


class OffloadTests(unittest.TestCase):
    def test_stream_retrieval_runs_outside_event_loop_thread(self):
        storage = Mock()
        storage.get_session.return_value = Mock(user_id="u")
        storage.get_messages.return_value = []
        thread_ids = []

        def retrieve(*args):
            thread_ids.append(threading.get_ident())
            return None, [], []

        async def scenario():
            main_thread = threading.get_ident()
            with patch.object(chat, "StorageService", return_value=storage), \
                 patch.object(chat, "_rag_retrieve", side_effect=retrieve):
                response = await chat._stream_message(
                    chat.StreamChatRequest(session_id="s", content="依据2099年方案如何防治？"),
                    {"id": "u"}, Mock())
                events = [event async for event in response.body_iterator]
            self.assertTrue(events)
            self.assertNotEqual(thread_ids, [main_thread])
            self.assertEqual(len(thread_ids), 1)
        asyncio.run(scenario())

    def test_image_upload_runs_inference_on_worker(self):
        app = FastAPI()
        app.include_router(chat.router)
        app.dependency_overrides[chat.require_phone_verified] = lambda: {"id": "u"}
        app.dependency_overrides[chat.get_db] = lambda: Mock()
        storage = Mock()
        storage.get_session.return_value = Mock(user_id="u")
        worker_ids = []

        def vision(*args, **kwargs):
            worker_ids.append(threading.get_ident())
            return {"success": True}

        async def scenario():
            loop_thread = threading.get_ident()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://test") as client:
                response = await client.post("/api/chat/vision/upload", data={"session_id": "s"},
                                             files={"file": ("valid.png", base64.b64decode(image_data()), "image/png")})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(worker_ids), 1)
            self.assertNotEqual(worker_ids[0], loop_thread)

        with patch.object(chat, "StorageService", return_value=storage), \
             patch.object(chat, "vision_analysis", side_effect=vision), \
             patch.object(chat, "_save_vision_upload", return_value="/api/files/test.png"):
            asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
