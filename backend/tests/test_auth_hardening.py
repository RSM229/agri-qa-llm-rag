"""登录频控与 CORS 默认值的回归测试。

对应修复：
3. `CORS_ORIGINS` 默认值曾是 `["*"]`，叠加 `allow_credentials=True`，浏览器会回显任意
   Origin，等于对全网开放带凭证的跨域访问。
4. `/api/auth/login` 原先没有任何失败计数，可无限撞库（短信侧反倒一直有 60s 限制）。
"""
import time
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.security import OAuth2PasswordRequestForm

from app.config import settings
from app.routers import auth
from app.routers.auth import (
    _LOGIN_MAX_FAILURES,
    _LOGIN_WINDOW_SECONDS,
    get_password_hash,
    login,
)

KEY_PREFIX = "alice|10.0.0.1"


def _request(ip: str = "10.0.0.1"):
    request = Mock()
    request.client = Mock(host=ip)
    return request


def _call_login(password: str = "wrong", username: str = "alice", ip: str = "10.0.0.1"):
    return login(
        form_data=OAuth2PasswordRequestForm(username=username, password=password),
        http_request=_request(ip),
        db=Mock(),
    )


class LoginThrottleTests(unittest.TestCase):
    def setUp(self):
        auth._login_failures.clear()

    def tearDown(self):
        auth._login_failures.clear()

    @patch("app.routers.auth.StorageService")
    def test_wrong_password_is_recorded(self, storage):
        # 用户不存在时走不到 bcrypt，正好作为「无开销失败」样本
        storage.return_value.get_user_by_username.return_value = None
        with self.assertRaises(HTTPException) as error:
            _call_login()
        self.assertEqual(error.exception.status_code, 401)
        self.assertEqual(len(auth._login_failures[KEY_PREFIX]), 1)

    @patch("app.routers.auth.StorageService")
    def test_locks_after_max_failures(self, storage):
        storage.return_value.get_user_by_username.return_value = None
        for _ in range(_LOGIN_MAX_FAILURES):
            with self.assertRaises(HTTPException) as error:
                _call_login()
            self.assertEqual(error.exception.status_code, 401)

        with self.assertRaises(HTTPException) as error:
            _call_login()
        self.assertEqual(error.exception.status_code, 429)
        self.assertIn("Retry-After", error.exception.headers)

    @patch("app.routers.auth.StorageService")
    def test_locked_account_rejected_even_with_correct_password(self, storage):
        # 锁定优先于密码校验，避免撞库脚本靠响应差异探测账号是否存在
        storage.return_value.get_user_by_username.return_value = Mock(
            username="alice", password_hash=get_password_hash("right")
        )
        now = time.time()
        auth._login_failures[KEY_PREFIX] = [now] * _LOGIN_MAX_FAILURES

        with self.assertRaises(HTTPException) as error:
            _call_login(password="right")
        self.assertEqual(error.exception.status_code, 429)
        storage.return_value.get_user_by_username.assert_not_called()

    @patch("app.routers.auth.StorageService")
    def test_successful_login_clears_failures(self, storage):
        storage.return_value.get_user_by_username.return_value = Mock(
            username="alice", password_hash=get_password_hash("right")
        )
        now = time.time()
        auth._login_failures[KEY_PREFIX] = [now] * (_LOGIN_MAX_FAILURES - 1)

        result = _call_login(password="right")
        self.assertIn("access_token", result)
        self.assertNotIn(KEY_PREFIX, auth._login_failures)

    @patch("app.routers.auth.StorageService")
    def test_failures_expire_after_window(self, storage):
        storage.return_value.get_user_by_username.return_value = Mock(
            username="alice", password_hash=get_password_hash("right")
        )
        stale = time.time() - _LOGIN_WINDOW_SECONDS - 1
        auth._login_failures[KEY_PREFIX] = [stale] * _LOGIN_MAX_FAILURES

        result = _call_login(password="right")
        self.assertIn("access_token", result)

    @patch("app.routers.auth.StorageService")
    def test_other_accounts_are_not_affected(self, storage):
        storage.return_value.get_user_by_username.return_value = None
        auth._login_failures[KEY_PREFIX] = [time.time()] * _LOGIN_MAX_FAILURES

        with self.assertRaises(HTTPException) as error:
            _call_login(username="bob", ip="10.0.0.2")
        self.assertEqual(error.exception.status_code, 401)

    @patch("app.routers.auth.StorageService")
    def test_different_ip_has_separate_budget(self, storage):
        storage.return_value.get_user_by_username.return_value = None
        auth._login_failures[KEY_PREFIX] = [time.time()] * _LOGIN_MAX_FAILURES

        with self.assertRaises(HTTPException) as error:
            _call_login(username="alice", ip="10.0.0.99")
        self.assertEqual(error.exception.status_code, 401)


class CorsDefaultTests(unittest.TestCase):
    def test_default_origins_are_not_wildcard(self):
        # 通配符 + allow_credentials 会让任何站点带凭证跨域调接口
        self.assertNotIn("*", settings.CORS_ORIGINS)

    def test_default_origins_are_absolute_urls(self):
        for origin in settings.CORS_ORIGINS:
            with self.subTest(origin=origin):
                self.assertTrue(origin.startswith(("http://", "https://")))
                self.assertFalse(origin.endswith("/"))


if __name__ == "__main__":
    unittest.main()
