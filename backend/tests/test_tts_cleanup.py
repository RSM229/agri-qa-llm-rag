"""TTS 产物回收（B6-1 收尾）回归测试。

覆盖三条规则：超期回收、单用户超量回收、无元数据孤儿清扫；
以及不能误删的边界：非 tts_ 前缀、目录外记录、未超期的 TTS 文件。
"""
import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.db_models import FileCleanup, FileMeta, User
from app.services.storage_service import StorageService


class TTSCleanupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self._tmp.name) / "uploads"
        self.upload_dir.mkdir()
        self.addCleanup(self._tmp.cleanup)

        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.addCleanup(self.db.close)

        self.db.add(User(id="u1", username="u1", password_hash="x"))
        self.db.add(User(id="u2", username="u2", password_hash="x"))
        self.db.commit()

        self._patch = patch("app.config.settings.UPLOAD_DIR", str(self.upload_dir))
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.storage = StorageService(self.db)

    def _make_tts(self, user_id="u1", age_hours=0.0, size=64, name=None):
        name = name or f"tts_{uuid.uuid4()}.wav"
        path = self.upload_dir / name
        path.write_bytes(b"RIFF" + b"\x00" * size)
        if age_hours:
            old = time.time() - age_hours * 3600
            os.utime(path, (old, old))
        self.db.add(FileMeta(
            id=str(uuid.uuid4()), user_id=user_id, filename=name,
            original_name=name, file_type="audio/wav",
            file_size=str(size), file_path=str(path),
        ))
        self.db.commit()
        return path

    def test_expired_tts_is_removed_with_metadata(self):
        old = self._make_tts(age_hours=48)
        fresh = self._make_tts(age_hours=1)

        stats = self.storage.cleanup_tts_files(retention_hours=24, max_per_user=50)

        self.assertEqual(stats["expired"], 1)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        self.assertEqual(self.db.query(FileCleanup).count(), 0)
        remaining = [m.filename for m in self.db.query(FileMeta).all()]
        self.assertEqual(remaining, [fresh.name])

    def test_over_quota_keeps_newest(self):
        paths = [self._make_tts(age_hours=h) for h in (5, 4, 3, 2, 1)]

        stats = self.storage.cleanup_tts_files(retention_hours=24, max_per_user=2)

        self.assertEqual(stats["over_quota"], 3)
        self.assertEqual(stats["expired"], 0)
        # age 越小越新：保留 age=1h、2h 两份
        self.assertTrue(paths[3].exists())
        self.assertTrue(paths[4].exists())
        for p in paths[:3]:
            self.assertFalse(p.exists())
        self.assertEqual(self.db.query(FileMeta).count(), 2)

    def test_quota_is_per_user(self):
        a1 = self._make_tts(user_id="u1", age_hours=3)
        a2 = self._make_tts(user_id="u1", age_hours=2)
        b1 = self._make_tts(user_id="u2", age_hours=3)
        b2 = self._make_tts(user_id="u2", age_hours=2)

        stats = self.storage.cleanup_tts_files(retention_hours=24, max_per_user=1)

        self.assertEqual(stats["over_quota"], 2)
        self.assertFalse(a1.exists())
        self.assertTrue(a2.exists())
        self.assertFalse(b1.exists())
        self.assertTrue(b2.exists())

    def test_orphan_wav_without_metadata_is_swept(self):
        orphan = self.upload_dir / "tts_legacy_orphan.wav"
        orphan.write_bytes(b"RIFF" + b"\x00" * 32)
        old = time.time() - 72 * 3600
        os.utime(orphan, (old, old))

        stats = self.storage.cleanup_tts_files(retention_hours=24)

        self.assertEqual(stats["orphans"], 1)
        self.assertFalse(orphan.exists())

    def test_fresh_orphan_is_kept(self):
        # 刚写完还没登记元数据的文件不能被当成孤儿清掉
        orphan = self.upload_dir / "tts_inflight.wav"
        orphan.write_bytes(b"RIFF" + b"\x00" * 32)

        stats = self.storage.cleanup_tts_files(retention_hours=24)

        self.assertEqual(stats["orphans"], 0)
        self.assertTrue(orphan.exists())

    def test_non_tts_files_are_untouched(self):
        upload = self.upload_dir / "uuid-image.jpg"
        upload.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)
        old = time.time() - 720 * 3600
        os.utime(upload, (old, old))
        self.db.add(FileMeta(
            id=str(uuid.uuid4()), user_id="u1", filename=upload.name,
            original_name="leaf.jpg", file_type="image/jpeg",
            file_size="20", file_path=str(upload),
        ))
        self.db.commit()

        stats = self.storage.cleanup_tts_files(retention_hours=1)

        self.assertEqual((stats["expired"], stats["over_quota"], stats["orphans"]), (0, 0, 0))
        self.assertTrue(upload.exists())
        self.assertEqual(self.db.query(FileMeta).count(), 1)

    def test_record_outside_upload_dir_is_not_deleted(self):
        outside = Path(self._tmp.name) / "outside" / "tts_evil.wav"
        outside.parent.mkdir()
        outside.write_bytes(b"RIFF" + b"\x00" * 16)
        self.db.add(FileMeta(
            id=str(uuid.uuid4()), user_id="u1", filename="../outside/tts_evil.wav",
            original_name="tts_evil.wav", file_type="audio/wav",
            file_size="20", file_path=str(outside),
        ))
        self.db.commit()

        self.storage.cleanup_tts_files(retention_hours=0.1, max_per_user=1)

        self.assertTrue(outside.exists())

    def test_missing_file_only_clears_metadata(self):
        meta = self._make_tts(age_hours=0)
        meta.unlink()  # 文件被手工删掉，元数据残留

        stats = self.storage.cleanup_tts_files(retention_hours=24)

        self.assertEqual(stats["vanished"], 1)
        self.assertEqual(self.db.query(FileMeta).count(), 0)

    def test_dry_run_changes_nothing(self):
        old = self._make_tts(age_hours=48)

        stats = self.storage.cleanup_tts_files(retention_hours=24, dry_run=True)

        self.assertEqual(stats["expired"], 1)
        self.assertTrue(old.exists())
        self.assertEqual(self.db.query(FileMeta).count(), 1)

    def test_cleanup_is_idempotent(self):
        self._make_tts(age_hours=48)
        self.storage.cleanup_tts_files(retention_hours=24)
        again = self.storage.cleanup_tts_files(retention_hours=24)

        self.assertEqual((again["expired"], again["over_quota"], again["orphans"]), (0, 0, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
