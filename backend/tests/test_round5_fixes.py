"""Fifth audit regressions: authentication and complete rebuild inputs."""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import bcrypt
from fastapi import HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from app.database import Base, enable_sqlite_foreign_keys
from app.routers import auth, knowledge
from app.services.storage_service import StorageService
from app.services.rag import indexer, retriever
from app.services.rag.vector_store import LocalVectorStore


class FifthAuthTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        event.listen(self.engine, 'connect', enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        self.current = self.storage.create_user('web', 'unused')
        self.target = self.storage.create_user('target', auth.get_password_hash('correct-password'))
        self.request = Mock(client=Mock(host='audit-client'))

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def bind(self, password='wrong'):
        return auth.wx_bind_account(auth.WxBindRequest(username='target', password=password),
                                    {'id':self.current.id}, self.db, self.request)

    def test_non_wechat_account_cannot_probe_target_password(self):
        with patch.object(auth, 'verify_password') as verify:
            with self.assertRaises(HTTPException) as error:
                self.bind()
            self.assertEqual(error.exception.status_code, 403)
            verify.assert_not_called()

    def test_binding_and_password_login_share_lock_in_both_directions(self):
        self.current.wechat_openid = 'wx-test'
        self.db.commit()
        for _ in range(auth._LOGIN_MAX_FAILURES):
            with self.assertRaises(HTTPException) as error:
                self.bind()
            self.assertEqual(error.exception.status_code, 401)
        with self.assertRaises(HTTPException) as error:
            auth.login(OAuth2PasswordRequestForm(username='target', password='correct-password'), self.request, self.db)
        self.assertEqual(error.exception.status_code, 429)
        with self.assertRaises(HTTPException) as error:
            self.bind('correct-password')
        self.assertEqual(error.exception.status_code, 429)

    def test_new_long_passwords_include_every_byte(self):
        first = 'A' * 72 + 'X'
        hashed = auth.get_password_hash(first)
        self.assertTrue(auth.verify_password(first, hashed))
        self.assertFalse(auth.verify_password('A' * 72 + 'Y', hashed))
        self.assertTrue(auth.verify_password('农业' * 30, auth.get_password_hash('农业' * 30)))
        self.assertFalse(auth.verify_password('a' * 1025, hashed))
        self.assertFalse(auth.verify_password('password', 'broken-hash'))

    def test_legacy_bcrypt_login_upgrades_without_invalidating_identity(self):
        self.target.password_hash = bcrypt.hashpw(b'legacy-password', bcrypt.gensalt()).decode()
        self.db.commit()
        identifier, version = self.target.id, self.target.auth_version
        response = auth.login(OAuth2PasswordRequestForm(username='target', password='legacy-password'), self.request, self.db)
        self.assertTrue(response['access_token'])
        self.assertTrue(self.target.password_hash.startswith('pbkdf2_sha256$'))
        self.assertEqual((self.target.id, self.target.auth_version), (identifier, version))
        ambiguous = bcrypt.hashpw(b'A' * 72, bcrypt.gensalt()).decode()
        self.assertFalse(auth.verify_password('A' * 72 + 'different suffix', ambiguous))

    def test_new_password_policy_on_register_change_and_reset(self):
        for password in ('', 'short', '农' * 342):
            for constructor, values in ((auth.UserCreate, {'username':'valid','password':password}),
                                        (auth.PasswordChange, {'old_password':'old','new_password':password}),
                                        (auth.ResetPassword, {'new_password':password})):
                with self.assertRaises(ValidationError):
                    constructor(**values)
        for username in ('', '   ', 'a' * 51):
            with self.assertRaises(ValidationError):
                auth.UserCreate(username=username, password='valid-password')

    def test_shared_failure_budget_remains_locked_across_sessions(self):
        engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            for _ in range(auth._LOGIN_MAX_FAILURES): auth._record_login_failure(db, 'locked', 'client')
        with Session(engine) as db:
            with self.assertRaises(HTTPException): auth._assert_login_allowed(db, 'locked', 'client')
            auth._assert_login_allowed(db, 'other', 'client')
        engine.dispose()


class FifthKnowledgeTests(unittest.TestCase):
    def test_rebuild_includes_only_current_published_database_rows(self):
        engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(engine)
        class Model:
            def __init__(self, *args): pass
            def encode(self, texts, **kwargs): return [[1.,0.] for _ in texts]
        with Session(engine) as db, tempfile.TemporaryDirectory() as folder:
            storage = StorageService(db)
            item = storage.create_knowledge(title='online', content='old imported text', category='disease', status='published')
            storage.update_knowledge(item.id, content='latest published text')
            twin = storage.create_knowledge(title='same text different source', content='latest published text', category='disease', status='published')
            draft = storage.create_knowledge(title='draft', content='private draft', category='disease', status='draft')
            old = LocalVectorStore(folder, 'audit')
            old.add(['kb:deleted:0'], ['stale deleted content'], [{}], [[1.,0.]])
            database_docs = indexer.load_database_knowledge(db)
            with patch.object(indexer, 'SentenceTransformer', Model), \
                 patch.object(indexer, 'load_knowledge_docs', return_value=[]), \
                 patch.object(indexer, 'load_structured_knowledge', return_value=[]):
                count = indexer.build_index(folder, folder, 'audit', True, database_docs=database_docs, structured_dirs=[])
            result = LocalVectorStore(folder, 'audit')._docs
            self.assertEqual(count, 2)
            self.assertEqual({d['metadata']['knowledge_id'] for d in result}, {item.id,twin.id})
            self.assertEqual({d['text'] for d in result}, {'latest published text'})
            self.assertFalse(any(d['id'].startswith('kb:' + draft.id) for d in result))
        engine.dispose()

    def test_admin_rebuild_allows_database_only_source(self):
        with patch.object(indexer, 'load_database_knowledge', return_value=[{'id':'database-doc'}]), \
             patch.object(indexer, 'DEFAULT_KNOWLEDGE_DIRS', []), \
             patch('app.services.rag.build_index', return_value=1) as build:
            response = knowledge.rebuild_vector_index({'id':'admin'}, Mock())
        self.assertTrue(response['forced'])
        self.assertNotIn('database_docs', build.call_args.kwargs)

    def test_title_year_and_field_year_use_same_filter(self):
        docs = [
            {'text':'2023年资料','metadata':{'title':'2023年防治方案'}},
            {'text':'2024年资料','metadata':{'source_year':2024}},
            {'text':'通用资料','metadata':{'title':'通用技术'}},
        ]
        store = SimpleNamespace(_docs=docs, count=lambda:len(docs))
        with patch.object(retriever, 'get_store', return_value=(store,None)), \
             patch.object(retriever, '_vector_candidates', return_value=[]), \
             patch.object(retriever, '_get_bm25', return_value=SimpleNamespace(search=lambda query, top_k:[(0,9),(1,8),(2,7)])):
            hits = retriever.retrieve('2099年水稻防治', use_lexical=True)
            self.assertEqual(hits, [])
            hits = retriever.retrieve('2023年水稻防治', use_lexical=True)
            self.assertIn('2023年资料', [d['text'] for d in hits])
            self.assertNotIn('2024年资料', [d['text'] for d in hits])
