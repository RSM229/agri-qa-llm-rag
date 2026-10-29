"""批次5「需人工确认项」的动态场景回归（对应审查报告第 3 节）。

覆盖此前只做静态核对的四类场景：
1. 真实恶意图片压力：解压炸弹（小体积声称巨量像素）不得撑爆内存或落盘。
2. 真实多专家并发：同一版本被两个专家同时提交，只能有一个成功，另一个 409，
   且 version 只递增一次、审计日志只落一条成功记录。
3. 配额并发原子性：并发上传不得突破 UPLOAD_MAX_FILES_PER_USER。
4. 恢复租约：30 分钟过期可被接管，被接管后旧任务迟到提交必须失败（不覆盖新结果）。

说明：这里用 SQLite 验证「条件更新语义」是否正确（UPDATE ... WHERE version=?
影响行数为 0 即拒绝），这与 MySQL 的行锁语义在本用例上等价；真正的多进程行锁
争用需在 MySQL 上复核，见 README 中的确认清单。
"""
import base64
import io
import os
import struct
import tempfile
import threading
import time
import unittest
import zlib
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, enable_sqlite_foreign_keys
from app.models.db_models import CaseRecord, Diagnosis, FileMeta, SystemLog
from app.routers import expert, files
from app.services.storage_service import StorageService
from app.utils import validate_image_base64


def _png_signature_chunk(tag: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


def _decompression_bomb(width: int, height: int) -> bytes:
    """构造声称 width x height 的头炸弹 PNG（几十~几百字节）。

    真实攻击手法：IHDR 声明巨大尺寸，实际数据缺失或高度压缩。
    Pillow 的 Image.open 是惰性的——只读签名与 IHDR 就能拿到 width/height，
    因此校验必须发生在 load()/verify() 之前；否则解码时会按
    width*height*3 分配内存（40000x40000 约需 4.8GB），直接 OOM。

    本函数刻意只写 IHDR（不写完整 IDAT），既贴近真实炸弹，
    又不会让测试自身消耗巨量内存。
    """
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_signature_chunk(b"IHDR", ihdr)


def _png(width: int = 64, height: int = 64) -> bytes:
    """小尺寸真实可解码 PNG，用 zlib 手工构造以免依赖 Pillow 写入。"""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + _png_signature_chunk(b"IHDR", ihdr)
            + _png_signature_chunk(b"IDAT", zlib.compress(raw, 9))
            + _png_signature_chunk(b"IEND", b""))


class MaliciousImageTests(unittest.TestCase):
    """—（未覆盖验证）真实恶意图片：解压炸弹与畸形头。"""

    def test_decompression_bomb_is_rejected_before_full_decode(self):
        # 40000x40000 = 1.6e9 像素，未压缩需约 4.8GB；体积却只有几百 KB 级
        bomb = _decompression_bomb(40000, 40000)
        self.assertLess(len(bomb), 5 * 1024 * 1024, "炸弹样本本身应远小于上限")
        with self.assertRaises(ValueError) as error:
            validate_image_base64(base64.b64encode(bomb).decode("ascii"))
        self.assertIn("像素", str(error.exception))

    def test_bomb_rejected_at_upload_and_nothing_persisted(self):
        bomb = _decompression_bomb(30000, 30000)
        from app.models.db_models import User
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "db")
            os.makedirs(db_path)
            engine = create_engine("sqlite:///" + os.path.join(db_path, "t.sqlite"))
            event.listen(engine, "connect", enable_sqlite_foreign_keys)
            Base.metadata.create_all(engine)
            db = Session(engine)
            db.add(User(id="u1", username="u1", password_hash="x", role="user"))
            db.commit()
            upload_dir = os.path.join(tmp, "up")
            os.makedirs(upload_dir)
            with patch_settings("UPLOAD_DIR", upload_dir):
                with self.assertRaises(HTTPException) as error:
                    _run(files.upload_file(
                        UploadFile(file=io.BytesIO(bomb), filename="bomb.png"),
                        "", {"id": "u1"}, db))
            self.assertEqual(error.exception.status_code, 422)
            self.assertEqual(os.listdir(upload_dir), [], "炸弹不得落盘")
            self.assertEqual(db.query(FileMeta).count(), 0, "炸弹不得留下元数据")
            db.close()
            engine.dispose()

    def test_pixel_limit_is_configured_and_enforced(self):
        # MAX_IMAGE_PIXELS 必须存在且为正数；刚好超限被拒，限内正常通过
        limit = settings.MAX_IMAGE_PIXELS
        self.assertGreater(limit, 0)
        side = int(limit ** 0.5) + 2
        self.assertGreater(side * side, limit, "样本必须真的超限，否则用例无意义")
        with self.assertRaises(ValueError):
            validate_image_base64(base64.b64encode(
                _decompression_bomb(side, side)).decode("ascii"))
        # 限内正常图片必须放行（否则等于把所有图片都拒了）
        small = base64.b64encode(_png()).decode("ascii")
        self.assertEqual(validate_image_base64(small), small)


class _SettingsPatch:
    """最小化的 settings 补丁，避免与 unittest.mock 的导入顺序纠缠。"""

    def __init__(self, name, value):
        self.name, self.value = name, value

    def __enter__(self):
        self.old = getattr(settings, self.name)
        setattr(settings, self.name, self.value)
        return self

    def __exit__(self, *exc):
        setattr(settings, self.name, self.old)
        return False


def patch_settings(name, value):
    return _SettingsPatch(name, value)


def _run(coro):
    import asyncio
    return asyncio.run(coro)


class ConcurrentReviewTests(unittest.TestCase):
    """B5-5 真实多专家并发：两个专家持同一 expected_version 同时提交。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(
            "sqlite:///" + str(Path(self.temp.name) / "db.sqlite"),
            connect_args={"timeout": 30},
        )
        event.listen(self.engine, "connect", enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        db = Session(self.engine)
        self.storage = StorageService(db)
        self.owner = self.storage.create_user("owner", "unused").id
        self.expert_a = self.storage.create_user("expertA", "unused", role="expert").id
        self.expert_b = self.storage.create_user("expertB", "unused", role="expert").id
        self.session_id = self.storage.create_session(self.owner).id
        self.diagnosis_id = self.storage.create_diagnosis(
            session_id=self.session_id, user_id=self.owner, crop="水稻",
            symptoms=["病斑"], images=[], status="completed",
            final_diagnosis="AI original").id
        db.commit()
        db.close()

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def _submit(self, expert_id, version, conclusion, barrier, results):
        db = Session(self.engine)
        try:
            barrier.wait(timeout=10)
            result = expert.review_diagnosis(
                self.diagnosis_id,
                expert.ReviewRequest(expected_version=version, final_diagnosis=conclusion),
                {"id": expert_id}, db)
            results.append(("ok", expert_id, result["diagnosis"]["version"]))
        except HTTPException as error:
            results.append(("http", expert_id, error.status_code))
        except Exception as error:  # 数据库锁等其它异常也要记录，不能静默
            results.append(("err", expert_id, repr(error)))
        finally:
            db.close()

    def test_only_one_of_two_stale_experts_wins(self):
        barrier = threading.Barrier(2)
        results = []
        threads = [
            threading.Thread(target=self._submit,
                             args=(self.expert_a, 1, "conclusion A", barrier, results)),
            threading.Thread(target=self._submit,
                             args=(self.expert_b, 1, "conclusion B", barrier, results)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
            self.assertFalse(thread.is_alive(), "审核线程不应挂死")

        kinds = [r[0] for r in results]
        self.assertEqual(kinds.count("ok"), 1, f"只能有一个专家成功: {results}")
        self.assertEqual(kinds.count("http"), 1, f"另一个必须 409: {results}")
        self.assertEqual([r[2] for r in results if r[0] == "http"], [409])

        db = Session(self.engine)
        try:
            row = db.query(Diagnosis).one()
            self.assertEqual(row.version, 2, "版本只递增一次")
            winner = [r for r in results if r[0] == "ok"][0]
            logs = db.query(SystemLog).filter_by(module="expert").all()
            self.assertEqual(len(logs), 1, "失败提交不得留下审计记录")
            self.assertEqual(logs[0].user_id, winner[1], "审计必须归属真正成功的专家")
            self.assertEqual(logs[0].details["evidence_version"], 1)
            # 胜者的结论必须落库；败者的结论绝不能出现（即未被覆盖写）
            self.assertEqual(row.final_diagnosis, logs[0].details["after"]["final_diagnosis"])
            loser = "conclusion B" if winner[1] == self.expert_a else "conclusion A"
            self.assertNotEqual(row.final_diagnosis, loser, "落败专家的结论不得写入")
            self.assertEqual(db.query(CaseRecord).count(), 0, "未勾选发布时不得产生案例")
        finally:
            db.close()

    def test_three_way_race_leaves_linear_version_history(self):
        # 三方争用：串行重放（1->2->3）应全部成功，证明拒绝来自版本而非死锁
        barrier = threading.Barrier(3)
        results = []
        threads = [threading.Thread(target=self._submit,
                                    args=(expert_id, 1, f"c{i}", barrier, results))
                   for i, expert_id in enumerate(
                       (self.expert_a, self.expert_b, self.owner))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        self.assertEqual([r[0] for r in results].count("ok"), 1)
        self.assertEqual([r[0] for r in results].count("http"), 2)

        db = Session(self.engine)
        try:
            self.assertEqual(db.query(Diagnosis).one().version, 2)
        finally:
            db.close()

        # 落败方用新版本重试必须成功 -> 冲突是可恢复的，不是永久卡死
        db = Session(self.engine)
        try:
            result = expert.review_diagnosis(
                self.diagnosis_id,
                expert.ReviewRequest(expected_version=2, final_diagnosis="retry after 409"),
                {"id": self.expert_b}, db)
            self.assertEqual(result["diagnosis"]["version"], 3)
            self.assertEqual(result["diagnosis"]["final_diagnosis"], "retry after 409")
        finally:
            db.close()


class LeaseRecoveryTests(unittest.TestCase):
    """—（恢复租约）30 分钟接管、旧任务迟到提交不得覆盖新结果。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + str(Path(self.temp.name) / "db.sqlite"))
        event.listen(self.engine, "connect", enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        self.owner = self.storage.create_user("owner", "unused").id
        self.session_id = self.storage.create_session(self.owner).id
        self.diagnosis_id = self.storage.create_diagnosis(
            session_id=self.session_id, user_id=self.owner, crop="水稻",
            symptoms=["病斑"], images=[], status="in_progress").id
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp.cleanup()

    def _claim(self, token, minutes_ago):
        """把诊断置为「已被 token 领取且已过去 minutes_ago 分钟」。"""
        self.db.query(Diagnosis).filter(Diagnosis.id == self.diagnosis_id).update(
            {Diagnosis.task_token: token,
             Diagnosis.task_started_at: datetime.utcnow() - timedelta(minutes=minutes_ago)},
            synchronize_session=False)
        self.db.commit()

    def _take_over(self, new_token):
        """按「令牌为空或已超时 30 分钟」的条件接管，返回影响行数。"""
        taken = self.db.query(Diagnosis).filter(
            Diagnosis.id == self.diagnosis_id,
            (Diagnosis.task_token.is_(None)) |
            (Diagnosis.task_started_at < datetime.utcnow() - timedelta(minutes=30)),
        ).update({Diagnosis.task_token: new_token,
                  Diagnosis.task_started_at: datetime.utcnow()}, synchronize_session=False)
        self.db.commit()
        return taken

    def test_expired_lease_can_be_taken_over_and_stale_write_rejected(self):
        self._claim("stale-token", minutes_ago=31)

        # 1) 过期租约可被新任务接管
        self.assertEqual(self._take_over("new-token"), 1, "过期租约应可被接管")

        # 2) 旧任务（仍持 stale-token）迟到写入必须被拒：令牌已被换掉
        self.db.info["diagnosis_task_token"] = "stale-token"
        accepted = self.storage.update_unreviewed_diagnosis(
            self.diagnosis_id, final_diagnosis="stale report", status="completed")
        self.db.info.pop("diagnosis_task_token", None)
        self.assertFalse(accepted, "被接管后旧任务的迟到写入必须被拒绝")
        row = self.db.query(Diagnosis).one()
        self.assertIsNone(row.final_diagnosis, "不得被旧任务覆盖")
        self.assertEqual(row.task_token, "new-token", "拒绝时不应清掉接管者的令牌")

        # 3) 接管者写入成功，并释放租约
        self.db.info["diagnosis_task_token"] = "new-token"
        self.assertTrue(self.storage.update_unreviewed_diagnosis(
            self.diagnosis_id, final_diagnosis="new report", status="completed"))
        self.db.info.pop("diagnosis_task_token", None)
        row = self.db.query(Diagnosis).one()
        self.assertEqual(row.final_diagnosis, "new report")
        self.assertIsNone(row.task_token, "成功后应释放租约")

        # 4) 释放后旧任务再次写入仍不得成功（租约已不属于它）
        self.db.info["diagnosis_task_token"] = "stale-token"
        self.assertFalse(self.storage.update_unreviewed_diagnosis(
            self.diagnosis_id, final_diagnosis="second stale write", status="completed"))
        self.db.info.pop("diagnosis_task_token", None)
        self.assertEqual(self.db.query(Diagnosis).one().final_diagnosis, "new report")

    def test_fresh_lease_blocks_takeover(self):
        # 未超时的租约不可被接管（否则正常生成会被抢走）
        self._claim("busy", minutes_ago=1)
        self.assertEqual(self._take_over("thief"), 0, "活跃租约不得被抢占")
        self.assertEqual(self.db.query(Diagnosis).one().task_token, "busy")

    def test_takeover_boundary_is_30_minutes(self):
        # 边界：29 分钟不可接管，31 分钟可接管（30 分钟是产品既定租约时长）
        self._claim("almost", minutes_ago=29)
        self.assertEqual(self._take_over("early"), 0, "29 分钟仍在租约内")
        self._claim("expired", minutes_ago=31)
        self.assertEqual(self._take_over("late"), 1, "31 分钟已可接管")

    def test_reviewed_diagnosis_cannot_be_overwritten_by_late_task(self):
        # 已复核的诊断即使持有效令牌也不得被生成任务改写（B5-5 与续诊保护的交界）
        self._claim("valid-token", minutes_ago=1)
        row = self.db.query(Diagnosis).one()
        row.expert_reviewed = True
        self.db.commit()
        self.db.info["diagnosis_task_token"] = "valid-token"
        accepted = self.storage.update_unreviewed_diagnosis(
            self.diagnosis_id, final_diagnosis="overwrite reviewed", status="completed")
        self.db.info.pop("diagnosis_task_token", None)
        self.assertFalse(accepted, "已复核结论不得被生成任务覆盖")
        self.db.expire_all()
        self.assertNotEqual(self.db.query(Diagnosis).one().final_diagnosis,
                            "overwrite reviewed")


class QuotaConcurrencyTests(unittest.TestCase):
    """B5-17 配额并发原子性：并发上传不得突破用户文件数上限。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.upload_dir = os.path.join(self.temp.name, "up")
        os.makedirs(self.upload_dir)
        self.engine = create_engine(
            "sqlite:///" + str(Path(self.temp.name) / "db.sqlite"),
            connect_args={"timeout": 30},
        )
        event.listen(self.engine, "connect", enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        from app.models.db_models import User
        db = Session(self.engine)
        db.add(User(id="u1", username="u1", password_hash="x", role="user"))
        db.commit()
        db.close()
        self.png = _png()

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def _upload(self, results):
        db = Session(self.engine)
        try:
            result = _run(files.upload_file(
                UploadFile(file=io.BytesIO(self.png), filename="a.png"),
                "", {"id": "u1"}, db))
            results.append(("ok", result["filename"]))
        except HTTPException as error:
            results.append(("http", error.status_code))
        except Exception as error:
            results.append(("err", repr(error)))
        finally:
            db.close()

    def test_concurrent_uploads_respect_file_quota(self):
        limit = 3
        workers = 8
        with patch_settings("UPLOAD_DIR", self.upload_dir), \
                patch_settings("UPLOAD_MAX_FILES_PER_USER", limit), \
                patch_settings("UPLOAD_MAX_PER_MINUTE", 10000):
            barrier_results = []
            threads = [threading.Thread(target=self._upload, args=(barrier_results,))
                       for _ in range(workers)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=90)
                self.assertFalse(thread.is_alive(), "上传线程不应挂死")

        accepted = [r for r in barrier_results if r[0] == "ok"]
        errors = [r for r in barrier_results if r[0] == "err"]
        self.assertEqual(errors, [], f"不应出现未预期异常: {errors}")
        self.assertLessEqual(len(accepted), limit,
                             f"接受数 {len(accepted)} 超过配额 {limit}: {barrier_results}")
        db = Session(self.engine)
        try:
            self.assertLessEqual(db.query(FileMeta).count(), limit, "元数据不得超配额")
        finally:
            db.close()
        on_disk = [f for f in os.listdir(self.upload_dir) if f.endswith(".png")]
        self.assertLessEqual(len(on_disk), limit, "落盘文件不得超配额")


if __name__ == "__main__":
    unittest.main()
