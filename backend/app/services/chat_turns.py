"""Durable request deduplication and cross-worker per-session generation leases."""
import hashlib
import json
import uuid
from datetime import datetime, timedelta
from fastapi import HTTPException
from sqlalchemy import or_
from app.database import SessionLocal
from app.models.db_models import ChatSession, ChatTurn, Message, User


def claim(request, user):
    request_id = request.request_id or str(uuid.uuid4())
    payload = request.model_dump(exclude={"request_id"})
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    token = str(uuid.uuid4())
    with SessionLocal() as db:
        db.query(User).filter_by(id=user["id"]).update({User.id: User.id}, synchronize_session=False)
        session = db.query(ChatSession).filter_by(id=request.session_id, user_id=user["id"]).first()
        if not session:
            raise HTTPException(404, "Session not found")
        # This UPDATE serializes claims even when requests arrive on different workers.
        claimed = db.query(ChatSession).filter_by(id=request.session_id).filter(or_(
            ChatSession.generation_token.is_(None),
            ChatSession.generation_started_at < datetime.utcnow() - timedelta(minutes=30),
        )).update({ChatSession.generation_token: token,
                   ChatSession.generation_started_at: datetime.utcnow()}, synchronize_session=False)
        previous = db.query(ChatTurn).filter_by(session_id=request.session_id, request_id=request_id).first()
        if previous:
            db.rollback()
            if previous.fingerprint != fingerprint:
                raise HTTPException(409, "请求ID已用于其他内容")
            if previous.status == "completed":
                return None, previous.result
            raise HTTPException(409, "该请求正在处理或已中断，请刷新历史记录")
        if not claimed:
            db.rollback()
            raise HTTPException(409, "会话正在生成回答，请等待完成")
        active = db.query(ChatSession.id).filter(ChatSession.user_id == user["id"],
            ChatSession.id != request.session_id, ChatSession.generation_token.isnot(None),
            ChatSession.generation_started_at >= datetime.utcnow() - timedelta(minutes=30)).count()
        if active and user.get("role") != "admin":
            db.rollback()
            raise HTTPException(429, "已有回答正在生成，请等待完成")
        db.add(ChatTurn(id=token, session_id=request.session_id, user_id=user["id"], request_id=request_id,
                        fingerprint=fingerprint, status="running"))
        db.commit()
    return token, None


def finish(session_id, token, result=None):
    with SessionLocal() as db:
        db.query(ChatTurn).filter_by(id=token).update(
            {ChatTurn.status: "completed" if result else "interrupted", ChatTurn.result: result})
        db.query(ChatSession).filter_by(id=session_id, generation_token=token).update(
            {ChatSession.generation_token: None, ChatSession.generation_started_at: None})
        db.commit()


def saved_result(message_id):
    with SessionLocal() as db:
        message = db.get(Message, message_id)
        if not message:
            raise ValueError("Session deleted")
        return {"success": True, "message_id": message.id, "content": message.content,
                "reasoning_content": message.reasoning_content or "",
                "sources": (message.meta or {}).get("retrieved_sources", []),
                "citations": (message.meta or {}).get("citations", [])}
