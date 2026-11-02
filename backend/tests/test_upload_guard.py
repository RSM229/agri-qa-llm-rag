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
from contextlib import contextmanager
from typing import Iterator
from unittest.mock import Mock, patch

from fastapi import HTTPException, UploadFile
from PIL import Image
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, enable_sqlite_foreign_keys
from app.models.db_models import CaseRecord, FileMeta, User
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


def _real_png() -> bytes:
    """真实可解码 PNG：上传现在除魔数外还过 Pillow 像素校验，假数据会被 422。"""
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), "green").save(buffer, format="PNG")
    return buffer.getvalue()


def _real_jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), "green").save(buffer, format="JPEG")
    return buffer.getvalue()


@contextmanager
def _real_db(tmp_path: str) -> Iterator[Session]:
    """B5-16 后 get_file/upload_file 会查 CaseRecord、FileMeta 与用户配额，
    Mock() 不可迭代，这里用真实 SQLite 会话。db_path 应与上传目录分开，
    否则 sqlite 文件会混进「落盘了哪些文件」的断言。"""
    db_path = os.path.join(tmp_path, "db")
    os.makedirs(db_path, exist_ok=True)
    engine = create_engine("sqlite:///" + os.path.join(db_path, "guard.sqlite"))
    event.listen(engine, "connect", enable_sqlite_foreign_keys)
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add(User(id="test", username="test", password_hash="x", role="user"))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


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
        # 客户端把 PNG 说成 .html，落盘仍必须是 .png，否则回放就会变成页面。
        # 上传现在还会过 Pillow 解码与像素校验，因此用真实 PNG 而非裸魔数。
        with tempfile.TemporaryDirectory() as tmp, _real_db(tmp) as db:
            with patch.object(settings, "UPLOAD_DIR", tmp):
                result = asyncio.run(upload_file(file=_upload(_real_png(), "evil.html"),
                                                 session_id="", current_user={"id": "test"},
                                                 db=db))
                saved = [f for f in os.listdir(tmp) if f != "db"]
            self.assertTrue(result["filename"].endswith(".png"))
            self.assertEqual(saved, [result["filename"]])

    def test_undecodable_image_is_rejected_by_pixel_validation(self):
        # 只有魔数、无法解码的伪图片必须在落盘前被拒（B5-17 完整校验）
        with tempfile.TemporaryDirectory() as tmp, _real_db(tmp) as db:
            with patch.object(settings, "UPLOAD_DIR", tmp):
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(upload_file(file=_upload(PNG_HEADER, "fake.png"),
                                            session_id="", current_user={"id": "test"},
                                            db=db))
                self.assertEqual(error.exception.status_code, 422)
                self.assertEqual([f for f in os.listdir(tmp) if f.endswith(".png")], [])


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
        # B5-16 后 get_file 会查 FileMeta 与已发布案例，Mock() 不可迭代，用真实会话
        with tempfile.TemporaryDirectory() as tmp, _real_db(tmp) as db:
            name = "a.jpg"
            with open(os.path.join(tmp, name), "wb") as fh:
                fh.write(_real_jpeg())
            db.add(FileMeta(id="f1", user_id="test", filename=name, file_type="image/jpeg"))
            db.commit()
            with patch.object(settings, "UPLOAD_DIR", tmp):
                response = get_file(name, db, {"id": "test", "role": "user"})
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", response.headers["content-security-policy"])
        self.assertEqual(response.media_type, "image/jpeg")

    def test_private_image_requires_owner_or_privileged_role(self):
        # B5-16：私有图片对匿名与他人一律 404，属主与专家/管理员可读
        with tempfile.TemporaryDirectory() as tmp, _real_db(tmp) as db:
            name = "b.jpg"
            with open(os.path.join(tmp, name), "wb") as fh:
                fh.write(_real_jpeg())
            db.add(FileMeta(id="f2", user_id="test", filename=name, file_type="image/jpeg"))
            db.commit()
            with patch.object(settings, "UPLOAD_DIR", tmp):
                for identity in (None, {"id": "stranger", "role": "user"}):
                    with self.assertRaises(HTTPException) as error:
                        get_file(name, db, identity)
                    self.assertEqual(error.exception.status_code, 404)
                self.assertEqual(get_file(name, db, {"id": "test"}).status_code, 200)
                self.assertEqual(get_file(name, db, {"id": "expert", "role": "expert"}).status_code, 200)

    def test_published_case_image_is_anonymously_accessible(self):
        # B5-8/16：仅被已发布案例引用的图片才允许匿名读取（原始诊断图片不公开）
        with tempfile.TemporaryDirectory() as tmp, _real_db(tmp) as db:
            name = "c.jpg"
            url = f"/api/files/{name}"
            with open(os.path.join(tmp, name), "wb") as fh:
                fh.write(_real_jpeg())
            db.add(FileMeta(id="f3", user_id="test", filename=name, file_type="image/jpeg"))
            db.add(CaseRecord(id="case1", images=[url], status="published",
                              question="公开问题", expert_diagnosis="结论"))
            db.commit()
            with patch.object(settings, "UPLOAD_DIR", tmp):
                self.assertEqual(get_file(name, db, None).status_code, 200)
            db.query(CaseRecord).update({"status": "draft"})
            db.commit()
            with patch.object(settings, "UPLOAD_DIR", tmp):
                with self.assertRaises(HTTPException) as error:
                    get_file(name, db, None)
                self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
