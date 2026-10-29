from typing import Annotated, List, Optional, Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user, require_phone_verified
from app.services.storage_service import StorageService
from app.utils import to_iso

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class SessionCreate(BaseModel):
    title: str = Field("新会话", min_length=1, max_length=200)
    session_type: Literal["chat", "diagnosis", "image"] = "chat"


class SessionUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    status: Optional[Literal["active", "completed", "archived"]] = None


class SessionResponse(BaseModel):
    id: str
    title: str
    session_type: str
    status: str
    created_at: str
    updated_at: str


class MessageResponse(BaseModel):
    id: str
    sequence: Optional[int] = None
    role: str
    content: str
    reasoning_content: Optional[str] = None
    message_type: str
    images: List[str] = []
    metadata: dict = {}
    created_at: str


class ExportRequest(BaseModel):
    format: Literal["markdown", "json", "txt"] = "markdown"


class MessageCreate(BaseModel):
    role: Literal["user"] = "user"
    content: str = Field(min_length=1, max_length=6000)
    # 图片、来源、推理过程与assistant/system消息只能由服务端生成。
    model_config = {"extra": "forbid"}


@router.post("", response_model=SessionResponse)
def create_session(
    session: SessionCreate,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    new_session = storage.create_session(current_user["id"], session.title, session.session_type)
    return SessionResponse(
        id=new_session.id,
        title=new_session.title,
        session_type=new_session.session_type,
        status=new_session.status,
        created_at=to_iso(new_session.created_at),
        updated_at=to_iso(new_session.updated_at)
    )


@router.get("", response_model=List[SessionResponse])
def list_sessions(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    session_type: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    # 默认给到上限：前端会话列表未传 limit，默认值过小会让历史会话被静默截断
    limit: int = Query(200, ge=1, le=200)
):
    storage = StorageService(db)
    # 原先声明了 skip/limit 却没传给 storage，等于全量返回，分页参数形同虚设
    sessions = storage.get_sessions(current_user["id"], session_type=session_type, skip=skip, limit=limit)
    return [SessionResponse(
        id=s.id,
        title=s.title,
        session_type=s.session_type,
        status=s.status,
        created_at=to_iso(s.created_at),
        updated_at=to_iso(s.updated_at)
    ) for s in sessions]


@router.get("/{session_id}", response_model=SessionResponse)
def get_session(
    session_id: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionResponse(
        id=session.id,
        title=session.title,
        session_type=session.session_type,
        status=session.status,
        created_at=to_iso(session.created_at),
        updated_at=to_iso(session.updated_at)
    )


@router.put("/{session_id}", response_model=SessionResponse)
def update_session(
    session_id: str,
    update: SessionUpdate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    if update.title is not None:
        session.title = update.title
    if update.status is not None:
        session.status = update.status
    db.commit()
    db.refresh(session)

    return SessionResponse(
        id=session.id,
        title=session.title,
        session_type=session.session_type,
        status=session.status,
        created_at=to_iso(session.created_at),
        updated_at=to_iso(session.updated_at)
    )


@router.delete("/{session_id}")
def delete_session(
    session_id: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    storage.delete_session(session_id)
    return {"success": True, "message": "Session deleted"}


@router.delete("/clear/{session_type}")
def clear_sessions(
    session_type: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """清除当前用户指定类型的全部会话。"""
    if session_type not in {"chat", "diagnosis", "image", "all"}:
        raise HTTPException(status_code=400, detail="Invalid session type")
    storage = StorageService(db)
    removed = 0
    for item in storage.get_sessions(current_user["id"]):
        if session_type == "all" or item.session_type == session_type:
            removed += int(storage.delete_session(item.id))
    return {"success": True, "removed": removed}


@router.get("/{session_id}/messages", response_model=List[MessageResponse])
def get_messages(
    session_id: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(500, ge=1, le=500),
    before_sequence: Optional[int] = Query(None, ge=1),
):
    """读取最近的消息，限制单次读取规模。"""
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = storage.get_messages(session_id, limit=limit, before_sequence=before_sequence)
    return [MessageResponse(
        id=m.id,
        sequence=m.sequence,
        role=m.role,
        content=m.content,
        reasoning_content=m.reasoning_content,
        message_type=m.message_type,
        images=m.images or [],
        metadata=m.meta or {},
        created_at=to_iso(m.created_at)
    ) for m in messages]


@router.post("/{session_id}/export")
def export_session(
    session_id: str,
    request: ExportRequest,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = storage.get_messages(session_id, limit=2001)
    if len(messages) > 2000:
        raise HTTPException(status_code=413, detail="会话过大，请分段导出")

    if request.format == "markdown":
        lines = [f"# {session.title}\n"]
        for msg in messages:
            role = "用户" if msg.role == "user" else "AI助手"
            lines.append(f"## {role} ({to_iso(msg.created_at)})\n")
            lines.append(f"{msg.content}\n")
            if msg.reasoning_content:
                lines.append(f"> 思考过程: {msg.reasoning_content}\n")
        content = "\n".join(lines)
        return {"content": content, "filename": f"{session.title}.md"}

    elif request.format == "json":
        import json
        data = {
            "session": {
                "id": session.id,
                "title": session.title,
                "type": session.session_type,
                "created_at": to_iso(session.created_at),
            },
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "reasoning_content": m.reasoning_content,
                    "message_type": m.message_type,
                    "images": m.images,
                    "metadata": m.meta,
                    "created_at": to_iso(m.created_at)
                }
                for m in messages
            ]
        }
        return {"content": json.dumps(data, ensure_ascii=False, indent=2), "filename": f"{session.title}.json"}

    else:  # txt
        lines = [f"{session.title}\n"]
        for msg in messages:
            role = "用户" if msg.role == "user" else "AI助手"
            lines.append(f"[{role}] {to_iso(msg.created_at)}: {msg.content}")
        content = "\n".join(lines)
        return {"content": content, "filename": f"{session.title}.txt"}


@router.post("/{session_id}/messages")
def add_message(
    session_id: str,
    message: MessageCreate,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    msg = storage.add_message(
        session_id=session_id,
        role=message.role,
        content=message.content,
    )
    return MessageResponse(
        id=msg.id,
        role=msg.role,
        content=msg.content,
        reasoning_content=msg.reasoning_content,
        message_type=msg.message_type,
        images=msg.images or [],
        metadata=msg.meta or {},
        created_at=to_iso(msg.created_at)
    )
