from typing import Annotated
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_user
from app.services.storage_service import StorageService

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class SessionCreate(BaseModel):
    title: str = "新会话"


class SessionResponse(BaseModel):
    id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = {
        "json_encoders": {
            datetime: lambda v: v.isoformat()
        }
    }


class MessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    reasoning_content: str | None
    created_at: datetime

    model_config = {
        "json_encoders": {
            datetime: lambda v: v.isoformat()
        }
    }


@router.get("", response_model=list[SessionResponse])
def get_sessions(current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    sessions = storage.get_sessions(current_user["id"])
    return sessions


@router.post("", response_model=SessionResponse)
def create_session(session: SessionCreate, current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    new_session = storage.create_session(current_user["id"], session.title)
    return new_session


@router.get("/{session_id}/messages", response_model=list[MessageResponse])
def get_messages(session_id: str, current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = storage.get_messages(session_id)
    return messages


@router.patch("/{session_id}/title", response_model=SessionResponse)
def update_session_title(session_id: str, session: SessionCreate, current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    existing_session = storage.get_session(session_id)
    if not existing_session or existing_session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    updated_session = storage.update_session_title(session_id, session.title)
    return updated_session


@router.delete("/{session_id}")
def delete_session(session_id: str, current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    success = storage.delete_session(session_id)
    return {"success": success}
