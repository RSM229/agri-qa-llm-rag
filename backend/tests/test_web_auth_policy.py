import asyncio
from datetime import timedelta
import json
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.routers import auth, chat, sessions, favorites
from app.services.storage_service import StorageService


class WebAuthPolicyTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.app = FastAPI()
        for router in (auth.router, chat.router, sessions.router, favorites.router):
            self.app.include_router(router)
        def test_db():
            with Session(self.engine) as db:
                yield db
        self.app.dependency_overrides[get_db] = test_db

    def tearDown(self):
        self.engine.dispose()

    def test_web_registration_and_password_login_need_no_phone(self):
        with Session(self.engine) as db:
            invitation = auth.issue_registration_invitation(auth.InvitationRequest(username='web-user'), db)['invitation_code']
        async def scenario():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test") as client:
                registered = await client.post("/api/auth/register", json={
                    "username": "web-user", "password": "test-password", "invitation_code": invitation, "phone": "13800000000"})
                self.assertEqual(registered.status_code, 200, registered.text)
                self.assertIsNone(registered.json()["phone"])
                self.assertFalse(registered.json()["phone_verified"])
                login = await client.post("/api/auth/login", data={"username": "web-user", "password": "test-password"})
                headers = {"Authorization": "Bearer " + login.json()["access_token"]}
                created = await client.post("/api/sessions", headers=headers, json={"title": "no-phone"})
                self.assertEqual(created.status_code, 200, created.text)
                sid = created.json()["id"]
                with patch("app.services.chat_turns.SessionLocal", side_effect=lambda: Session(self.engine)), patch.object(chat, "SessionLocal", side_effect=lambda: Session(self.engine)), patch.object(chat, "_rag_retrieve", return_value=(None, [], [])):
                    response = await client.post("/api/chat/stream", headers=headers,
                        json={"session_id": sid, "content": "依据2099年方案如何防治？"})
                self.assertEqual(response.status_code, 200, response.text)
                events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
                done = next(event for event in events if event.get("type") == "done")
                favorite = await client.post("/api/favorites", headers=headers, json={
                    "item_type": "message", "item_id": done["message_id"], "content": "test"})
                self.assertEqual(favorite.status_code, 200, favorite.text)
        asyncio.run(scenario())

    def test_wechat_tokens_keep_phone_requirement_and_cannot_spoof_password_method(self):
        with Session(self.engine) as db:
            user = StorageService(db).create_user("wx-user", "test-hash")
            token = auth.user_access_token(user, timedelta(minutes=5), login_method="wechat")
            invalid = auth.create_access_token({"sub": user.id, "ver": 0, "kind": "access"})
        async def scenario():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test") as client:
                response = await client.post("/api/sessions?login_method=password", headers={
                    "Authorization": "Bearer " + token, "X-Login-Method": "password"},
                    json={"title": "spoof", "login_method": "password"})
                self.assertEqual(response.status_code, 403, response.text)
                legacy = await client.post("/api/sessions", headers={"Authorization": "Bearer " + invalid}, json={})
                self.assertEqual(legacy.status_code, 401)
        asyncio.run(scenario())

    def test_verified_wechat_user_can_still_create_sessions(self):
        with Session(self.engine) as db:
            user = StorageService(db).create_user("wx-verified", "test-hash", phone="13800000000")
            token = auth.user_access_token(user, timedelta(minutes=5), login_method="wechat")
        async def scenario():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test") as client:
                response = await client.post("/api/sessions", headers={"Authorization": "Bearer " + token}, json={})
                self.assertEqual(response.status_code, 200, response.text)
        asyncio.run(scenario())
