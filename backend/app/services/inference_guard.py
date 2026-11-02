"""Bound inference work for the entire ASGI request, including streamed output."""
import threading
import anyio

from starlette.responses import JSONResponse


class InferenceGuardMiddleware:
    def __init__(self, app, max_concurrent: int, max_body_bytes: int,
                 max_import_bytes: int, upload_timeout: float = 30):
        self.app = app
        self.slots = threading.BoundedSemaphore(max_concurrent)
        self.max_body_bytes = max_body_bytes
        self.max_import_bytes = max_import_bytes
        self.upload_timeout = upload_timeout

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "").rstrip("/")
        protected = (path == "/api/chat" or path.startswith("/api/chat/") or path.startswith('/api/learning/')
                     or (path.startswith("/api/sessions/") and (path.endswith("/messages") or path.endswith("/export")))
                     or path in ("/api/knowledge/import", "/api/knowledge/import/json",
                                 "/api/knowledge/rebuild-index"))
        if scope["type"] != "http" or scope["method"] != "POST" or not protected:
            return await self.app(scope, receive, send)
        acquired = False
        def acquire():
            nonlocal acquired
            if acquired:
                return
            from fastapi import HTTPException
            if not self.slots.acquire(blocking=False):
                raise HTTPException(503, "推理服务繁忙，请稍后重试", headers={"Retry-After": "2"})
            acquired = True
        scope["acquire_inference"] = acquire
        try:
            limit = (self.max_import_bytes if path.startswith("/api/knowledge/")
                     else self.max_body_bytes)
            headers = dict(scope.get("headers", []))
            try:
                declared = int(headers.get(b"content-length", b"0"))
            except ValueError:
                return await JSONResponse({"detail": "无效的请求长度"}, 400)(scope, receive, send)
            if declared > limit:
                return await JSONResponse({"detail": "请求内容过大"}, 413)(scope, receive, send)

            # 在 JSON/multipart 解析前限制实际字节数，也覆盖无 Content-Length 的请求。
            body = bytearray()
            try:
                with anyio.fail_after(self.upload_timeout):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        chunk = message.get("body", b"")
                        if len(body) + len(chunk) > limit:
                            return await JSONResponse({"detail": "请求内容过大"}, 413)(scope, receive, send)
                        body.extend(chunk)
                        if not message.get("more_body", False):
                            break
            except TimeoutError:
                return await JSONResponse({"detail": "上传超时，请重试"}, 408)(scope, receive, send)

            delivered = False

            async def replay():
                nonlocal delivered, body
                if delivered:
                    return await receive()
                delivered = True
                payload = bytes(body)
                body = bytearray()
                return {"type": "http.request", "body": payload, "more_body": False}

            # 不使用 BaseHTTPMiddleware：名额直到 SSE 完成/断开才释放。
            await self.app(scope, replay, send)
        finally:
            if acquired:
                self.slots.release()
