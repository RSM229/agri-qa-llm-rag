import unittest
import asyncio
from unittest.mock import Mock, patch

from fastapi import FastAPI
import httpx

from app.routers import knowledge


class KnowledgeJsonHttpTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(knowledge.router)
        app.dependency_overrides[knowledge.get_current_active_user] = lambda: {"id": "expert", "role": "expert"}
        app.dependency_overrides[knowledge.get_db] = lambda: Mock()
        self.app = app
        self.importer_patch = patch.object(knowledge, "KnowledgeImporter")
        self.importer = self.importer_patch.start()
        self.importer.return_value.import_structured_data.return_value = {"successful": 1}

    def tearDown(self):
        self.importer_patch.stop()

    def upload(self, payload, filename="knowledge.json"):
        async def request():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                         base_url="http://test") as client:
                return await client.post("/api/knowledge/import/json",
                                         files={"file": (filename, payload, "application/json")})
        return asyncio.run(request())

    def test_valid_json_and_jsonl_reach_importer(self):
        for filename, payload in (("knowledge.json", b'{"content":"test"}'),
                                  ("KNOWLEDGE.JSONL", b'\xef\xbb\xbf{"content":"test"}\n')):
            response = self.upload(payload, filename)
            self.assertEqual(response.status_code, 200, response.text)
            self.importer.return_value.import_structured_data.assert_called_with(
                [{"content": "test"}], created_by="expert")

    def test_invalid_shapes_and_encoding_do_not_initialize_importer(self):
        for payload, status in ((b"not-json", 400), (b"\xff", 400), (b"[]", 400),
                                (b"null", 422), (b"[1]", 422), (b'{"content":123}', 422)):
            response = self.upload(payload)
            self.assertEqual(response.status_code, status, response.text)
        self.importer.assert_not_called()

    def test_over_limit_rejected_before_importer_creation(self):
        with patch.object(knowledge.settings, "MAX_KNOWLEDGE_IMPORT_SIZE", 8):
            response = self.upload(b'{"content":"oversized"}')
        self.assertEqual(response.status_code, 413)
        self.importer.assert_not_called()

    def test_regular_user_cannot_import(self):
        self.app.dependency_overrides[knowledge.get_current_active_user] = lambda: {"id": "u", "role": "user"}
        self.assertEqual(self.upload(b'{"content":"test"}').status_code, 403)
        self.importer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
