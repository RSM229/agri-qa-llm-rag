"""Password throttling uses isolated shared SQL state, not module dictionaries."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database import Base
from app.routers import auth
from app.models.db_models import AuthBudget
from app.config import settings

class LoginThrottleTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite:///:memory:')
        Base.metadata.create_all(self.engine)
        self.db=Session(self.engine)
    def tearDown(self):
        self.db.close(); self.engine.dispose()
    def call(self, username='alice', ip='10.0.0.1'):
        # _client_ip 在 AUTH_TRUSTED_PROXY_HOSTS 非空时会读 request.headers，
        # 故假请求必须带 headers，否则在容器（已配置 trusted proxy）下会 AttributeError。
        return auth.login(OAuth2PasswordRequestForm(username=username,password='wrong'),
                          SimpleNamespace(client=SimpleNamespace(host=ip),headers={}),self.db)
    def test_failure_is_durable_and_locks_after_five(self):
        with patch.object(auth,'verify_password',return_value=False):
            for _ in range(5):
                with self.assertRaises(HTTPException) as error: self.call()
                self.assertEqual(error.exception.status_code,401)
            self.db.close()
            with self.assertRaises(HTTPException) as error: self.call()
            self.assertEqual(error.exception.status_code,429)
        self.assertEqual(self.db.get(AuthBudget,auth._failure_key('alice','10.0.0.1')).hits,5)
    def test_unknown_identity_still_verifies_dummy_hash(self):
        with patch.object(auth,'verify_password',return_value=False) as verify:
            with self.assertRaises(HTTPException): self.call()
        self.assertEqual(verify.call_args.args[1],auth._DUMMY_PASSWORD_HASH)
    def test_other_ip_has_separate_failure_budget(self):
        for _ in range(5): auth._record_login_failure(self.db,'alice','10.0.0.1')
        with patch.object(auth,'verify_password',return_value=False):
            with self.assertRaises(HTTPException) as error: self.call(ip='10.0.0.2')
        self.assertEqual(error.exception.status_code,401)
    def test_successful_login_clears_shared_failure_state(self):
        from app.services.storage_service import StorageService
        StorageService(self.db).create_user('alice', auth._DUMMY_PASSWORD_HASH)
        for _ in range(4): auth._record_login_failure(self.db,'alice','10.0.0.1')
        with patch.object(auth,'verify_password',return_value=True): result=self.call()
        self.assertIn('access_token',result)
        self.assertIsNone(self.db.get(AuthBudget,auth._failure_key('alice','10.0.0.1')))


class CorsDefaultTests(unittest.TestCase):
    def test_default_origins_are_not_wildcard(self): self.assertNotIn('*',settings.CORS_ORIGINS)
    def test_default_origins_are_absolute_urls(self):
        for origin in settings.CORS_ORIGINS:
            self.assertTrue(origin.startswith(('http://','https://')))
            self.assertFalse(origin.endswith('/'))
