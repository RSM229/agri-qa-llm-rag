"""批次 7 审查问题（B7-1 ~ B7-12）回归测试。

覆盖后端可测部分：协议白名单、收藏目标校验、反馈按用户过滤/分页、
输入约束、反馈乐观锁与处理审计、浏览量原子递增、反馈归属错误统一、
专家发布审批矩阵、收藏分页与配额。
B7-1（管理员详情净化）与 B7-8（重建结果展示）属前端行为，由前端类型检查覆盖。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from fastapi import HTTPException

_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.database import Base, enable_sqlite_foreign_keys  # noqa: E402
from app.config import settings  # noqa: E402
from app.models.db_models import Knowledge  # noqa: E402
from app.services.storage_service import StorageService  # noqa: E402
from app.utils import validate_source_url  # noqa: E402
from app.routers import knowledge as knowledge_router  # noqa: E402
from app.routers import favorites as favorites_router  # noqa: E402
from app.routers import feedback as feedback_router  # noqa: E402
from app.routers import admin as admin_router  # noqa: E402


class BatchSevenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine('sqlite:///' + str(Path(self.temp.name) / 'db.sqlite'))
        event.listen(self.engine, 'connect', enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        self.owner_id = self.storage.create_user('owner', 'unused').id
        self.other_id = self.storage.create_user('other', 'unused').id
        self.expert_id = self.storage.create_user('expert', 'unused', role='expert').id
        self.admin_id = self.storage.create_user('admin', 'unused', role='admin').id

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp.cleanup()

    # --- B7-2：来源链接协议白名单 ---
    def test_source_url_scheme_whitelist(self):
        for bad in ("javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "ftp://x/y"):
            with self.assertRaises(ValueError):
                validate_source_url(bad)
        self.assertEqual(validate_source_url("https://example.org/a"), "https://example.org/a")
        self.assertEqual(validate_source_url(""), "")
        with self.assertRaises(ValidationError):
            knowledge_router.KnowledgeCreate(title="t", content="c", category="d",
                                             source_url="javascript:alert(1)")

    # --- B7-5：输入约束 ---
    def test_input_constraints(self):
        with self.assertRaises(ValidationError):
            knowledge_router.KnowledgeCreate(title="x" * 201, content="c", category="d")
        with self.assertRaises(ValidationError):
            feedback_router.FeedbackCreate(rating=5, comment="x" * 2001)
        with self.assertRaises(ValidationError):
            admin_router.SourceCreate(name="n", reliability=10)
        with self.assertRaises(ValidationError):
            favorites_router.FavoriteCreate(item_type="knowledge", metadata={"k": "x" * 25000})

    # --- B7-10：专家发布审批矩阵 ---
    def test_expert_publish_requires_admin(self):
        with patch.object(settings, "EXPERT_CAN_PUBLISH", False):
            payload = knowledge_router.KnowledgeCreate(
                title="标题", content="正文", category="disease", status="published")
            expert = {"id": self.expert_id, "role": "expert"}
            created = knowledge_router.create_knowledge(payload, expert, self.db)
            self.assertEqual(created.status, "draft")

            admin = {"id": self.admin_id, "role": "admin"}
            published = knowledge_router.create_knowledge(payload, admin, self.db)
            self.assertEqual(published.status, "published")

            draft = self.storage.create_knowledge(
                title="t", content="c", category="d", status="draft", created_by=self.expert_id)
            upd = knowledge_router.KnowledgeUpdate(expected_version=1, status="published")
            with self.assertRaises(HTTPException) as ctx:
                knowledge_router.update_knowledge(draft.id, upd, expert, self.db)
            self.assertEqual(ctx.exception.status_code, 403)

    # --- B7-7：浏览量原子递增 ---
    def test_view_count_increments(self):
        admin = {"id": self.admin_id, "role": "admin"}
        created = knowledge_router.create_knowledge(
            knowledge_router.KnowledgeCreate(title="t", content="c", category="d", status="published"),
            admin, self.db)
        first = knowledge_router.get_knowledge(created.id, None, self.db)
        self.assertEqual(first.view_count, 1)
        second = knowledge_router.get_knowledge(created.id, None, self.db)
        self.assertEqual(second.view_count, 2)

    # --- B7-3：收藏目标校验 ---
    def test_favorite_target_validation(self):
        user = {"id": self.owner_id, "role": "user"}
        with self.assertRaises(HTTPException) as ctx:
            favorites_router.create_favorite(
                favorites_router.FavoriteCreate(item_type="knowledge", item_id="missing"), user, self.db)
        self.assertEqual(ctx.exception.status_code, 400)

        draft = self.storage.create_knowledge(
            title="t", content="c", category="d", status="draft", created_by=self.expert_id)
        with self.assertRaises(HTTPException) as ctx2:
            favorites_router.create_favorite(
                favorites_router.FavoriteCreate(item_type="knowledge", item_id=draft.id), user, self.db)
        self.assertEqual(ctx2.exception.status_code, 403)

        # 自由快照（item_id 为空）仍允许
        ok = favorites_router.create_favorite(
            favorites_router.FavoriteCreate(item_type="knowledge", title="快照", content="x"), user, self.db)
        self.assertTrue(ok["success"])

        other_session = self.storage.create_session(self.other_id)
        other_msg = self.storage.add_message(other_session.id, "user", "hi")
        with self.assertRaises(HTTPException) as ctx3:
            favorites_router.create_favorite(
                favorites_router.FavoriteCreate(item_type="message", item_id=other_msg.id), user, self.db)
        self.assertEqual(ctx3.exception.status_code, 403)

    # --- B7-4：反馈按用户过滤 + 分页 ---
    def test_feedback_user_filter(self):
        self.storage.create_feedback(user_id=self.owner_id, rating=5, category="helpfulness", comment="a")
        self.storage.create_feedback(user_id=self.other_id, rating=3, category="helpfulness", comment="b")

        mine = self.storage.get_feedback_list(user_id=self.owner_id)
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0].user_id, self.owner_id)

        via_router = feedback_router.list_my_feedback(
            {"id": self.owner_id, "role": "user"}, self.db, skip=0, limit=50)
        self.assertEqual(len(via_router), 1)

    # --- B7-6：反馈乐观锁 + 处理历史 + 状态转换 ---
    def test_feedback_version_history_and_conflict(self):
        fb = self.storage.create_feedback(
            user_id=self.owner_id, rating=5, category="helpfulness", comment="c")
        self.assertEqual(fb.version, 1)

        updated = self.storage.update_feedback(
            fb.id, expected_version=1, changed_by=self.expert_id, status="resolved", reply="done")
        self.assertIsNotNone(updated)
        self.assertEqual(updated.version, 2)
        self.assertEqual(updated.status, "resolved")
        self.assertEqual(len(updated.meta["history"]), 1)
        self.assertEqual(updated.meta["history"][0]["by"], self.expert_id)

        stale = self.storage.update_feedback(
            fb.id, expected_version=1, changed_by=self.expert_id, status="reviewing", reply="x")
        self.assertIsNone(stale)

        expert = {"id": self.expert_id, "role": "expert"}
        with self.assertRaises(HTTPException) as ctx:
            feedback_router.update_feedback(
                fb.id, feedback_router.FeedbackUpdate(status="reviewing", expected_version=1),
                expert, self.db)
        self.assertEqual(ctx.exception.status_code, 409)

        # resolved -> submitted 不在允许矩阵内
        with self.assertRaises(HTTPException) as ctx2:
            feedback_router.update_feedback(
                fb.id, feedback_router.FeedbackUpdate(status="submitted", expected_version=2),
                expert, self.db)
        self.assertEqual(ctx2.exception.status_code, 400)

    # --- B7-6（并发）：条件更新保证只有一方生效，不出现丢失更新 ---
    def test_feedback_concurrent_update_loses_no_update(self):
        fb = self.storage.create_feedback(
            user_id=self.owner_id, rating=4, category="helpfulness", comment="并发")
        # 两个连接各自读到 v1，都带 expected_version=1 提交
        other_session = Session(self.engine)
        try:
            first = self.storage.update_feedback(
                fb.id, expected_version=1, changed_by=self.expert_id, status="reviewing")
            second = StorageService(other_session).update_feedback(
                fb.id, expected_version=1, changed_by=self.admin_id, status="resolved")
        finally:
            other_session.close()

        self.assertIsNotNone(first)
        self.assertIsNone(second)  # 后写的一方被版本条件挡下
        self.assertEqual(self.storage.get_feedback(fb.id).version, 2)

    # --- B7-9：反馈归属错误差异统一 ---
    def test_feedback_association_uniform_error(self):
        other_session = self.storage.create_session(self.other_id)
        other_msg = self.storage.add_message(other_session.id, "user", "hi")
        user = {"id": self.owner_id, "role": "user"}

        with self.assertRaises(HTTPException) as c1:
            feedback_router.create_feedback(
                feedback_router.FeedbackCreate(message_id=other_msg.id, rating=5), user, self.db)
        with self.assertRaises(HTTPException) as c2:
            feedback_router.create_feedback(
                feedback_router.FeedbackCreate(message_id="nonexistent", rating=5), user, self.db)
        self.assertEqual(c1.exception.status_code, c2.exception.status_code)
        self.assertEqual(c1.exception.detail, c2.exception.detail)

    # --- B7-11：收藏分页 + 累计计数 ---
    def test_favorites_pagination_and_count(self):
        user = {"id": self.owner_id, "role": "user"}
        for i in range(7):
            favorites_router.create_favorite(
                favorites_router.FavoriteCreate(item_type="knowledge", title=f"s{i}", content="x"),
                user, self.db)
        self.assertEqual(self.storage.count_favorites(self.owner_id), 7)
        self.assertEqual(len(self.storage.get_favorites(self.owner_id, skip=0, limit=5)), 5)
        self.assertEqual(len(self.storage.get_favorites(self.owner_id, skip=5, limit=5)), 2)

        listed = favorites_router.list_favorites(user, self.db, item_type=None, skip=0, limit=3)
        self.assertEqual(len(listed), 3)


if __name__ == "__main__":
    unittest.main()
