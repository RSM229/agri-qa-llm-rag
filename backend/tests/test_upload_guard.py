"""上传/回放防护的回归测试。

对应修复：
1. `/api/files/upload` 原先不校验类型，可上传 .html 后被同源渲染（存储型 XSS）；
   `/api/files/{name}` 原先无类型白名单，任意扩展名都会被回放。
2. 上传原先「整份读入内存后再判大小」，超大文件可直接把进程撑爆。
"""
import asyncio
import io
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException, UploadFile

from app.config import settings
from app.routers.chat import vision_upload
from app.routers.files import get_file, upload_file
from app.utils import read_upload_capped, servable_media_type, sniff_image

PNG_HEADER = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG_HEADER = b"\xff\xd8\xff\xe0" + b"\x00" * 64
GIF_HEADER = b"GIF89a" + b"\x00" * 64
WEBP_HEADER = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 64
HTML_BODY = b"<html><script>alert(document.cookie)</script></html>"


def _upload(data: bytes, filename: str = "file.png") -> UploadFile:
    return UploadFile(file=io.BytesIO(data), filename=filename)


class SniffImageTests(unittest.TestCase):
    def test_supported_images_are_identified_by_magic_bytes(self):
        for data, ext in (
            (PNG_HEADER, ".png"),
            (JPEG_HEADER, ".jpg"),
            (GIF_HEADER, ".gif"),
            (WEBP_HEADER, ".webp"),
        ):
            with self.subTest(ext=ext):
                hit = sniff_image(data)
                self.assertIsNotNone(hit)
                self.assertEqual(hit[0], ext)

    def test_html_disguised_as_image_is_rejected(self):
        # 文件名声明 .png 也没用，只看文件头
        self.assertIsNone(sniff_image(HTML_BODY))
        self.assertIsNone(sniff_image(b"<svg onload=alert(1)>"))

    def test_empty_payload_is_rejected(self):
        self.assertIsNone(sniff_image(b""))


class ServableMediaTypeTests(unittest.TestCase):
    def test_images_and_audio_are_servable(self):
        for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".wav", ".mp3"):
            with self.subTest(ext=ext):
                self.assertIsNotNone(servable_media_type(ext))

    def test_scriptable_types_are_not_servable(self):
        for ext in (".html", ".htm", ".svg", ".txt", ".json", ".js", ""):
            with self.subTest(ext=ext):
                self.assertIsNone(servable_media_type(ext))


class ReadUploadCappedTests(unittest.TestCase):
    def test_reads_full_content_when_under_limit(self):
        data = b"a" * 5000
        result = asyncio.run(read_upload_capped(_upload(data), 1024 * 1024))
        self.assertEqual(result, data)

    def test_rejects_payload_larger_than_limit(self):
        with self.assertRaises(HTTPException) as error:
            asyncio.run(read_upload_capped(_upload(b"a" * 4096), 1024, "图片"))
        self.assertEqual(error.exception.status_code, 413)

    def test_exact_limit_is_allowed(self):
        data = b"a" * 1024
        self.assertEqual(len(asyncio.run(read_upload_capped(_upload(data), 1024))), 1024)


class UploadRouteTests(unittest.TestCase):
    @patch("app.routers.files.StorageService")
    def test_non_image_upload_is_rejected_before_touching_disk(self, storage):
        with self.assertRaises(HTTPException) as error:
            asyncio.run(upload_file(file=_upload(HTML_BODY, "evil.png"), session_id="",
                                    current_user={"id": "test"}, db=Mock()))
        self.assertEqual(error.exception.status_code, 415)
        storage.return_value.create_file_meta.assert_not_called()

    @patch("app.routers.files.StorageService")
    def test_oversized_upload_is_rejected(self, storage):
        with patch.object(settings, "MAX_FILE_SIZE", 1024):
            with self.assertRaises(HTTPException) as error:
                asyncio.run(upload_file(file=_upload(PNG_HEADER * 16, "big.png"), session_id="",
                                        current_user={"id": "test"}, db=Mock()))
        self.assertEqual(error.exception.status_code, 413)
        storage.return_value.create_file_meta.assert_not_called()

    @patch("app.routers.files.StorageService")
    def test_server_decides_extension_from_content(self, storage):
        # 客户端把 PNG 说成 .html，落盘仍必须是 .png，否则回放就会变成页面
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(settings, "UPLOAD_DIR", tmp):
                result = asyncio.run(upload_file(file=_upload(PNG_HEADER, "evil.html"),
                                                 session_id="", current_user={"id": "test"},
                                                 db=Mock()))
            self.assertTrue(result["filename"].endswith(".png"))
            self.assertEqual(os.listdir(tmp), [result["filename"]])


class VisionUploadTests(unittest.TestCase):
    @patch("app.routers.chat.StorageService")
    def test_spoofed_content_type_is_rejected_by_magic_bytes(self, storage):
        # 图片问诊端点原先只信客户端声明的 content-type，改文件头复核后伪造类型无效
        storage.return_value.get_session.return_value = Mock(user_id="test")
        with self.assertRaises(HTTPException) as error:
            asyncio.run(vision_upload(session_id="s1", prompt="p", vision_provider="local",
                                      file=_upload(HTML_BODY, "evil.png"),
                                      current_user={"id": "test"}, db=Mock()))
        self.assertEqual(error.exception.status_code, 415)


class DownloadRouteTests(unittest.TestCase):
    def test_scriptable_extension_returns_404(self):
        # 文件真实存在也要 404：修复前这里会原样返回 HTML，浏览器同源渲染即可执行脚本
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "evil.html"), "wb") as fh:
                fh.write(HTML_BODY)
            with patch.object(settings, "UPLOAD_DIR", tmp):
                with self.assertRaises(HTTPException) as error:
                    get_file("evil.html", Mock())
        self.assertEqual(error.exception.status_code, 404)

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(HTTPException) as error:
            get_file("../etc/passwd", Mock())
        self.assertEqual(error.exception.status_code, 400)

    def test_image_response_carries_hardening_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = "a.jpg"
            with open(os.path.join(tmp, name), "wb") as fh:
                fh.write(JPEG_HEADER)
            with patch.object(settings, "UPLOAD_DIR", tmp):
                response = get_file(name, Mock())
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", response.headers["content-security-policy"])
        self.assertEqual(response.media_type, "image/jpeg")


if __name__ == "__main__":
    unittest.main()
