from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.database import get_db
from app.routers.auth import get_current_active_user, require_role
from app.services.storage_service import StorageService
from app.models.db_models import User, ChatSession, Message, Knowledge, Diagnosis, Feedback, CaseRecord
from app.utils import to_iso, validate_source_url

router = APIRouter(prefix="/api/admin", tags=["admin"])


class SourceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    url: str = Field(default="", max_length=500)
    publisher: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=5000)
    reliability: int = Field(default=3, ge=1, le=5)  # 1-5 可信度

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return validate_source_url(v)


class SourceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    url: Optional[str] = Field(default=None, max_length=500)
    publisher: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=5000)
    reliability: Optional[int] = Field(default=None, ge=1, le=5)

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        return validate_source_url(v)


def _source_to_response(s) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "url": s.url,
        "publisher": s.publisher,
        "description": s.description,
        "reliability": s.reliability,
        "created_at": to_iso(s.created_at),
        "updated_at": to_iso(s.updated_at),
    }


def _log_to_response(log) -> dict:
    return {
        "id": log.id,
        "level": log.level,
        "module": log.module,
        "message": log.message,
        "details": log.details or {},
        "user_id": log.user_id,
        "created_at": to_iso(log.created_at),
    }


@router.get("/stats", dependencies=[Depends(require_role(["admin", "expert"]))])
def system_stats(db: Annotated[Session, Depends(get_db)]):
    total_users = db.query(func.count(User.id)).scalar() or 0
    total_sessions = db.query(func.count(ChatSession.id)).scalar() or 0
    total_messages = db.query(func.count(Message.id)).scalar() or 0
    total_knowledge = db.query(func.count(Knowledge.id)).scalar() or 0
    published_knowledge = db.query(func.count(Knowledge.id)).filter(Knowledge.status == "published").scalar() or 0
    total_diagnosis = db.query(func.count(Diagnosis.id)).scalar() or 0
    total_feedback = db.query(func.count(Feedback.id)).scalar() or 0
    total_cases = db.query(func.count(CaseRecord.id)).scalar() or 0

    role_rows = db.query(User.role, func.count(User.id)).group_by(User.role).all()
    category_rows = db.query(Knowledge.category, func.count(Knowledge.id)).group_by(Knowledge.category).all()

    return {
        "users": total_users,
        "sessions": total_sessions,
        "messages": total_messages,
        "knowledge": total_knowledge,
        "knowledge_published": published_knowledge,
        "diagnosis": total_diagnosis,
        "feedback": total_feedback,
        "cases": total_cases,
        "users_by_role": {role: count for role, count in role_rows},
        "knowledge_by_category": {cat: count for cat, count in category_rows if cat},
    }


@router.get("/logs", dependencies=[Depends(require_role(["admin"]))])
def list_logs(
    db: Annotated[Session, Depends(get_db)],
    level: Optional[str] = Query(None),
    module: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    storage = StorageService(db)
    return [_log_to_response(log) for log in storage.get_logs(level=level, module=module, skip=skip, limit=limit)]


@router.post("/logs", dependencies=[Depends(require_role(["admin"]))])
def create_log(
    level: str,
    module: str,
    message: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    log = storage.add_log(level, module, message, user_id=current_user["id"])
    return {"success": True, "log": _log_to_response(log)}


@router.get("/knowledge-sources", dependencies=[Depends(require_role(["expert", "admin"]))])
def list_sources(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    return [_source_to_response(s) for s in storage.get_knowledge_sources()]


@router.post("/knowledge-sources", dependencies=[Depends(require_role(["expert", "admin"]))])
def create_source(
    request: SourceCreate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    source = storage.create_knowledge_source(
        name=request.name,
        url=request.url,
        publisher=request.publisher,
        description=request.description,
        reliability=request.reliability,
        created_by=current_user["id"],
    )
    return {"success": True, "source": _source_to_response(source)}


@router.put("/knowledge-sources/{source_id}", dependencies=[Depends(require_role(["expert", "admin"]))])
def update_source(
    source_id: str,
    request: SourceUpdate,
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    if not storage.get_knowledge_source(source_id):
        raise HTTPException(status_code=404, detail="知识来源不存在")
    source = storage.update_knowledge_source(source_id, **request.model_dump(exclude_unset=True))
    return {"success": True, "source": _source_to_response(source)}


@router.delete("/knowledge-sources/{source_id}", dependencies=[Depends(require_role(["admin"]))])
def delete_source(source_id: str, db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    if not storage.delete_knowledge_source(source_id):
        raise HTTPException(status_code=404, detail="知识来源不存在")
    return {"success": True}
