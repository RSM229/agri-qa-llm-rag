"""Batch 2: shared state, revocation, atomic consumption and account consistency."""
import asyncio
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from fastapi import FastAPI, HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from app.database import Base, get_db, enable_sqlite_foreign_keys
from app.models.db_models import User, AuthBudget, SmsChallenge
from app.routers import auth
from app.config import Settings
from app.services.storage_service import StorageService
from app.services.auth_state import reserve_sms, consume_sms, consume_budgets, digest

class BatchTwoTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.engine=create_engine('sqlite:///'+str(Path(self.tmp.name)/'test.db'),connect_args={'check_same_thread':False,'timeout':15})
        event.listen(self.engine,'connect',enable_sqlite_foreign_keys)
        Base.metadata.create_all(self.engine)
        self.db=Session(self.engine)
        self.user=StorageService(self.db).create_user('alice',auth._DUMMY_PASSWORD_HASH)
        self.uid=self.user.id
    def tearDown(self):
        self.db.close(); self.engine.dispose(); self.tmp.cleanup()
    def test_production_refuses_development_sms_configuration(self):
        with self.assertRaises(ValueError): Settings(_env_file=None,USE_MYSQL=False,SECRET_KEY='k'*48,APP_ENV='production',SMS_DEV_MODE=True)
    def test_development_sms_requires_loopback_even_when_enabled(self):
        request=SimpleNamespace(client=SimpleNamespace(host='203.0.113.1'), headers={})
        with patch.object(auth.settings,'APP_ENV','development'),patch.object(auth.settings,'SMS_DEV_MODE',True),patch.object(auth.settings,'SMS_API_URL',''),patch.object(auth.settings,'SMS_API_KEY',''):
            with self.assertRaises(HTTPException) as error:
                asyncio.run(auth.send_sms_code(auth.SendCodeRequest(phone='13800000000'),request,self.db))
        self.assertEqual(error.exception.status_code,503)
        self.assertEqual(self.db.query(SmsChallenge).count(),0)
    def test_development_code_is_returned_only_locally_and_not_stored_plaintext(self):
        request=SimpleNamespace(client=SimpleNamespace(host='127.0.0.1'), headers={})
        with patch.object(auth.settings,'APP_ENV','development'),patch.object(auth.settings,'SMS_DEV_MODE',True),patch.object(auth.settings,'SMS_API_URL',''),patch.object(auth.settings,'SMS_API_KEY',''):
            response=asyncio.run(auth.send_sms_code(auth.SendCodeRequest(phone='13800000000'),request,self.db))
        row=self.db.query(SmsChallenge).one()
        self.assertNotEqual(row.code_hash,response['dev_code'])
        self.assertEqual(row.code_hash,digest('code:13800000000:'+response['dev_code']))
    def test_logout_revokes_current_token_but_keeps_other_device(self):
        first=auth.user_access_token(self.user,timedelta(minutes=5))
        second=auth.user_access_token(self.user,timedelta(minutes=5))
        self.assertNotEqual(first,second)
        auth.logout(first,{'id':self.uid},self.db)
        with self.assertRaises(HTTPException): asyncio.run(auth.get_current_user(first,self.db))
        self.assertEqual(asyncio.run(auth.get_current_user(second,self.db))['id'],self.uid)
        with Session(self.engine) as other:
            self.assertIsNone(asyncio.run(auth.get_optional_user(first,other)))
    def test_shared_budget_admits_only_limit_under_concurrency(self):
        self.db.close()
        def attempt(_):
            with Session(self.engine) as db:
                try: consume_budgets(db,[('parallel-budget',5,3600)]); return 200
                except HTTPException as error: return error.status_code
        with ThreadPoolExecutor(max_workers=6) as pool: results=list(pool.map(attempt,range(12)))
        self.assertEqual(results.count(200),5)
        self.assertEqual(results.count(429),7)
    def test_correct_sms_is_consumed_once_across_sessions(self):
        reserve_sms(self.db,'13800000000','654321')
        self.db.close()
        barrier=threading.Barrier(2)
        def verify(_):
            with Session(self.engine) as db:
                barrier.wait()
                try:
                    result=auth.verify_sms_code(auth.VerifyCodeRequest(phone='13800000000',code='654321'),db)
                    return result['token_type']
                except HTTPException as error: return error.status_code
        with patch.object(auth,'get_password_hash',return_value='unused-random-hash'):
            with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(verify,range(2)))
        self.assertEqual(results.count('bearer'),1)
        self.assertEqual(results.count(400),1)
        self.assertEqual(self.db.query(User).filter(User.phone=='13800000000').count(),1)
    def test_sms_failure_attempts_are_shared_and_expiry_enforced(self):
        reserve_sms(self.db,'13800000000','654321')
        for _ in range(5):
            with Session(self.engine) as db:
                with self.assertRaises(HTTPException): consume_sms(db,'13800000000','wrong')
        with self.assertRaises(HTTPException): consume_sms(self.db,'13800000000','654321')
        self.assertEqual(self.db.query(SmsChallenge).one().attempts,5)
        self.db.rollback()
        self.db.query(SmsChallenge).update({'attempts':0,'expires_at':datetime.utcnow()-timedelta(seconds=1)})
        self.db.commit()
        with self.assertRaises(HTTPException): consume_sms(self.db,'13800000000','654321')
    def test_sms_conflict_rolls_back_consumption(self):
        owner=StorageService(self.db).create_user('owner','unused',phone='13800000000')
        reserve_sms(self.db,'13800000000','654321')
        with self.assertRaises(HTTPException) as conflict:
            auth.verify_sms_code(auth.VerifyCodeRequest(phone='13800000000',code='654321'),self.db,{'id':self.uid})
        self.assertEqual(conflict.exception.status_code,409)
        self.assertEqual(self.db.query(SmsChallenge).count(),1)
    def test_parallel_first_wechat_login_creates_one_complete_account(self):
        self.db.close()
        def create(_):
            with Session(self.engine) as db: return auth._finish_wx_login(db,'openid-same','unused',None)['user'].id
        with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(create,range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.db.query(User).count(),2)
        self.assertEqual(self.db.query(User).filter(User.wechat_openid=='openid-same').count(),1)
    def test_wechat_hash_and_database_work_leave_event_loop(self):
        import threading
        main_thread=threading.get_ident(); threads=[]
        async def upstream(request): return httpx.Response(200,json={'openid':'thread-check'})
        original=httpx.AsyncClient
        def client(**kwargs): return original(transport=httpx.MockTransport(upstream),**kwargs)
        def hash_password(value): threads.append(threading.get_ident()); return 'unused'
        with patch.object(auth.settings,'WX_APPID','test'),patch.object(auth.settings,'WX_SECRET','test'),patch.object(auth.httpx,'AsyncClient',client),patch.object(auth,'get_password_hash',hash_password):
            result=asyncio.run(auth.wx_login(auth.WxLoginRequest(code='test-code'),self.db))
        self.assertTrue(result['is_new_user'])
        self.assertTrue(all(t!=main_thread for t in threads))
    def test_stale_reset_snapshot_cannot_lose_version_increment(self):
        with Session(self.engine) as stale:
            cached=stale.get(User,self.uid)
            self.assertEqual(cached.auth_version,0)
            auth.reset_user_password(self.uid,auth.ResetPassword(new_password='first-new-password'),self.db)
            self.db.refresh(self.user)
            middle=auth.user_access_token(self.user,timedelta(minutes=5))
            auth.reset_user_password(self.uid,auth.ResetPassword(new_password='second-new-password'),stale)
        self.db.expire_all()
        self.assertEqual(self.db.get(User,self.uid).auth_version,2)
        with self.assertRaises(HTTPException): asyncio.run(auth.get_current_user(middle,self.db))
    def test_password_capability_matches_enforced_policy(self):
        for method,allowed in [('password',True),('wechat',False),('sms',False)]:
            token=auth.user_access_token(self.user,timedelta(minutes=5),method)
            current=asyncio.run(auth.get_current_user(token,self.db))
            response=auth.read_users_me(current,self.db)
            self.assertEqual(response.can_use_functions,allowed)
            if allowed: self.assertEqual(asyncio.run(auth.require_phone_verified(current))['id'],self.uid)
            else:
                with self.assertRaises(HTTPException): asyncio.run(auth.require_phone_verified(current))
    def test_expired_token_does_not_become_valid_after_logout_cleanup(self):
        expired=auth.create_access_token({'sub':self.uid,'ver':0,'kind':'access','login_method':'password'},timedelta(seconds=-1))
        with self.assertRaises(HTTPException): asyncio.run(auth.get_current_user(expired,self.db))

    def test_only_trusted_proxy_can_set_client_ip(self):
        import socket
        request=SimpleNamespace(client=SimpleNamespace(host='198.51.100.1'),headers={'x-forwarded-for':'203.0.113.8'})
        with patch.object(auth.settings,'AUTH_TRUSTED_PROXY_HOSTS',['frontend']), patch('socket.getaddrinfo',return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('172.18.0.4',0))]):
            self.assertEqual(auth._client_ip(request),'198.51.100.1')
            request.client.host='172.18.0.4'
            self.assertEqual(auth._client_ip(request),'203.0.113.8')
            request.headers['x-forwarded-for']='203.0.113.8, attacker'
            self.assertEqual(auth._client_ip(request),'172.18.0.4')

    def test_interleaved_resets_invalidate_token_issued_between_commits(self):
        read=threading.Event(); release=threading.Event()
        def hashed(value):
            if value=='second-password':
                read.set()
                if not release.wait(10): raise RuntimeError('test barrier timed out')
            return 'test-hash'
        def second():
            with Session(self.engine) as db:
                auth.reset_user_password(self.uid,auth.ResetPassword(new_password='second-password'),db)
        with patch.object(auth,'get_password_hash',side_effect=hashed):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(second)
                try:
                    self.assertTrue(read.wait(10))
                    auth.reset_user_password(self.uid,auth.ResetPassword(new_password='first-password'),self.db)
                    self.db.refresh(self.user)
                    middle=auth.user_access_token(self.user,timedelta(minutes=5))
                finally: release.set()
                future.result(timeout=10)
        self.db.expire_all()
        self.assertEqual(self.db.get(User,self.uid).auth_version,2)
        with self.assertRaises(HTTPException): asyncio.run(auth.get_current_user(middle,self.db))

    def test_http_logout_and_capabilities_use_signed_identity(self):
        app=FastAPI(); app.include_router(auth.router)
        def connection():
            with Session(self.engine) as db: yield db
        app.dependency_overrides[get_db]=connection
        token=auth.user_access_token(self.user,timedelta(minutes=5))
        async def scenario():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                headers={'Authorization':'Bearer '+token}
                me=await client.get('/api/auth/me',headers=headers)
                self.assertTrue(me.json()['can_use_functions'])
                self.assertEqual((await client.post('/api/auth/logout',headers=headers)).status_code,200)
                self.assertEqual((await client.get('/api/auth/me',headers=headers)).status_code,401)
        asyncio.run(scenario())

    def test_anonymous_registration_cannot_distinguish_existing_account(self):
        responses=[]
        for name in ('alice','never-registered'):
            with self.assertRaises(HTTPException) as error:
                auth.register(auth.UserCreate(username=name,password='a-test-password'),self.db)
            responses.append((error.exception.status_code,error.exception.detail))
        self.assertEqual(responses[0],responses[1])
        self.assertEqual(self.db.query(User).count(),1)

    def test_invitation_binds_identity_and_is_single_use(self):
        invitation=auth.issue_registration_invitation(auth.InvitationRequest(username='invited',email='invited@example.com'),self.db)
        code=invitation['invitation_code']
        for name,email in [('alice','invited@example.com'),('invited','other@example.com')]:
            with self.assertRaises(HTTPException):
                auth.register(auth.UserCreate(username=name,email=email,password='a-test-password',invitation_code=code),self.db)
        created=auth.register(auth.UserCreate(username='invited',email='invited@example.com',password='a-test-password',invitation_code=code,role='admin'),self.db)
        self.assertEqual(created.role,'user')
        with self.assertRaises(HTTPException):
            auth.register(auth.UserCreate(username='invited',email='invited@example.com',password='a-test-password',invitation_code=code),self.db)

    def test_parallel_registration_consumes_invitation_once(self):
        invitation=auth.issue_registration_invitation(auth.InvitationRequest(username='parallel'),self.db)
        code=invitation['invitation_code']; self.db.close()
        def create(_):
            with Session(self.engine) as db:
                try:
                    auth.register(auth.UserCreate(username='parallel',password='a-test-password',invitation_code=code),db)
                    return 200
                except HTTPException as error: return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool: statuses=list(pool.map(create,range(2)))
        self.assertEqual(sorted(statuses),[200,400])
        self.assertEqual(self.db.query(User).filter(User.username=='parallel').count(),1)

    def test_invitation_issuance_requires_administrator(self):
        app=FastAPI(); app.include_router(auth.router)
        def connection():
            with Session(self.engine) as db: yield db
        app.dependency_overrides[get_db]=connection
        token=auth.user_access_token(self.user,timedelta(minutes=5))
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                result=await client.post('/api/auth/registration-invitations',json={'username':'probe'},headers={'Authorization':'Bearer '+token})
                self.assertEqual(result.status_code,403)
        asyncio.run(check())

    def test_sensevoice_disables_intermediate_transcript_files(self):
        from app.services.ai.local_asr import _infer
        class Engine:
            def generate(self, **kwargs):
                self.kwargs=kwargs
                return [{'text':'测试文本'}]
        engine=Engine()
        self.assertEqual(_infer(engine,'unused.wav','yue'),'测试文本')
        self.assertIn('output_dir',engine.kwargs)
        self.assertIsNone(engine.kwargs['output_dir'])

    def test_search_does_not_treat_inferred_crop_as_explicit_filter(self):
        from app.routers import chat
        document={'text':'水稻资料','source':'legacy.md','type':'raw','score':0.8,'metadata':{}}
        with patch.object(chat,'extract_entities',return_value={'crops':['水稻'],'diseases':[],'pests':[]}),patch.object(chat,'retrieve',return_value=[document]) as search:
            result=chat.rag_search(chat.ChatMessage(session_id='unused',content='水稻病害症状'),{'id':'test'},None)
        self.assertEqual(len(result['results']),1)
        self.assertNotIn('filter_metadata',search.call_args.kwargs)
