"""分页参数护栏测试。

两类断言：
1. 端点签名里的 limit/skip 必须带 ge/le 约束（否则 le=1000000 能一次拉走全表）；
2. 存储层真的把 skip/limit 落到 SQL（历史缺陷：list_sessions 声明了分页却全量返回）。
"""
import inspect
import unittest

from app.routers import admin, auth, cases, chat, expert, knowledge, sessions
from app.services.storage_service import StorageService


def _param(func, name):
    return inspect.signature(func).parameters[name].default


def _bounds(field):
    """取出 FastAPI Query 上的 ge/le。

    pydantic v2 把这些约束放进 FieldInfo.metadata（annotated_types.Ge/Le），
    不再直接挂在对象属性上；v1 风格则可能有 .ge/.le。两种都兼容。
    """
    ge = getattr(field, "ge", None)
    le = getattr(field, "le", None)
    for meta in getattr(field, "metadata", []) or []:
        kind = type(meta).__name__
        if kind == "Ge":
            ge = meta.ge
        elif kind == "Le":
            le = meta.le
    return ge, le


class PaginationConstraintTests(unittest.TestCase):
    # (模块, 函数名, 期望的 limit 上限)
    ENDPOINTS = [
        (cases, "list_public_cases", 100),
        (knowledge, "list_knowledge", 100),
        (chat, "list_my_diagnoses", 100),
        (expert, "list_pending", 200),
        (expert, "list_cases", 200),
        (sessions, "list_sessions", 200),
        (admin, "list_logs", 500),
        (auth, "list_users", 200),
    ]

    def test_limit_has_upper_bound(self):
        for module, name, expected_max in self.ENDPOINTS:
            with self.subTest(endpoint=f"{module.__name__}.{name}"):
                limit = _param(getattr(module, name), "limit")
                ge, le = _bounds(limit)
                self.assertEqual(le, expected_max,
                                 f"{name} 的 limit 上限应为 {expected_max}")
                self.assertIsNotNone(ge, f"{name} 的 limit 缺少下界")

    def test_limit_default_within_bound(self):
        for module, name, _ in self.ENDPOINTS:
            with self.subTest(endpoint=f"{module.__name__}.{name}"):
                limit = _param(getattr(module, name), "limit")
                ge, le = _bounds(limit)
                self.assertGreaterEqual(limit.default, ge)
                self.assertLessEqual(limit.default, le)

    def test_skip_rejects_negative(self):
        skip_endpoints = [
            (cases, "list_public_cases"),
            (knowledge, "list_knowledge"),
            (chat, "list_my_diagnoses"),
            (sessions, "list_sessions"),
            (admin, "list_logs"),
            (auth, "list_users"),
        ]
        for module, name in skip_endpoints:
            with self.subTest(endpoint=f"{module.__name__}.{name}"):
                ge, _ = _bounds(_param(getattr(module, name), "skip"))
                self.assertEqual(ge, 0, f"{name} 的 skip 不应允许负数")

    def test_messages_limit_allows_full_history(self):
        """限 0 表示全部消息，前端依赖该语义，不能被改成 ge=1。"""
        limit = _param(sessions.get_messages, "limit")
        ge, le = _bounds(limit)
        self.assertEqual(limit.default, 0)
        self.assertEqual(ge, 0)
        self.assertEqual(le, 500)

    def test_messages_limit_allows_full_history(self):
        """限 0 表示全部消息，前端依赖该语义，不能被改成 ge=1。"""
        limit = _param(sessions.get_messages, "limit")
        ge, le = _bounds(limit)
        self.assertEqual(limit.default, 0)
        self.assertEqual(ge, 0)
        self.assertEqual(le, 500)


class _FakeQuery:
    def __init__(self):
        self.calls = []

    def filter(self, *args, **kwargs):
        self.calls.append(("filter",))
        return self

    def order_by(self, *args, **kwargs):
        self.calls.append(("order_by",))
        return self

    def offset(self, value):
        self.calls.append(("offset", value))
        return self

    def limit(self, value):
        self.calls.append(("limit", value))
        return self

    def all(self):
        return []


class _FakeDB:
    def __init__(self):
        self.query_obj = _FakeQuery()

    def query(self, *args, **kwargs):
        return self.query_obj


class SessionPaginationTests(unittest.TestCase):
    def _calls(self, **kwargs):
        db = _FakeDB()
        StorageService(db).get_sessions("user-1", **kwargs)
        return db.query_obj.calls

    def test_limit_and_skip_reach_sql(self):
        calls = self._calls(skip=20, limit=10)
        self.assertIn(("offset", 20), calls)
        self.assertIn(("limit", 10), calls)

    def test_no_limit_returns_all_when_unspecified(self):
        """clear_sessions 逐条删除时依赖全量返回，不能因为加了分页而漏删。"""
        calls = self._calls()
        self.assertFalse([c for c in calls if c[0] == "limit"])
        self.assertFalse([c for c in calls if c[0] == "offset"])


if __name__ == "__main__":
    unittest.main()
