from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user, require_phone_verified
from app.services.storage_service import StorageService
from app.models.db_models import Knowledge, Message, ChatSession, Diagnosis
from app.utils import to_iso

router = APIRouter(prefix="/api/favorites", tags=["favorites"])

ALLOWED_TYPES = {"message", "knowledge", "diagnosis"}
# B7-11：单用户收藏累计配额，超出后拒绝新增，避免无限累积大快照。
MAX_FAVORITES_PER_USER = 2000


class FavoriteCreate(BaseModel):
    item_type: str = Field(..., min_length=1, max_length=20)
    item_id: Optional[str] = None
    title: Optional[str] = Field(default="", max_length=200)
    content: Optional[str] = Field(default="", max_length=20000)
    metadata: dict = Field(default={})

    @field_validator("metadata")
    @classmethod
    def _check_metadata_size(cls, v: dict) -> dict:
        import json
        if len(json.dumps(v, ensure_ascii=False)) > 20 * 1024:
            raise ValueError("收藏元数据过大（上限 20KB）")
        return v


def _to_response(fav) -> dict:
    return {
        "id": fav.id,
        "item_type": fav.item_type,
        "item_id": fav.item_id,
        "title": fav.title,
        "content": fav.content,
        "metadata": fav.meta or {},
        "created_at": to_iso(fav.created_at),
    }


def _validate_favorite_target(item_type: str, item_id: str, user_id: str, role: str, db: Session) -> None:
    """B7-3：关联收藏必须指向存在且当前用户可见/可访问的目标。

    自由快照（item_id 为空）允许保留。
    """
    if item_type == "knowledge":
        knowledge = db.query(Knowledge).filter(Knowledge.id == item_id).first()
        if not knowledge:
            raise HTTPException(status_code=400, detail="关联的知识不存在")
        if role not in ("expert", "admin") and knowledge.status != "published":
            raise HTTPException(status_code=403, detail="无权收藏该知识")
    elif item_type == "message":
        message = db.query(Message).filter(Message.id == item_id).first()
        if not message:
            raise HTTPException(status_code=400, detail="关联的消息不存在")
        session = db.query(ChatSession).filter(ChatSession.id == message.session_id).first()
        if not session or session.user_id != user_id:
            raise HTTPException(status_code=403, detail="无权收藏该消息")
    elif item_type == "diagnosis":
        diagnosis = db.query(Diagnosis).filter(Diagnosis.id == item_id).first()
        if not diagnosis or diagnosis.user_id != user_id:
            raise HTTPException(status_code=403, detail="无权收藏该诊断")


@router.post("")
def create_favorite(
    request: FavoriteCreate,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    if request.item_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"item_type 需为 {ALLOWED_TYPES}")

    storage = StorageService(db)
    # B7-11：累计配额检查。
    if storage.count_favorites(current_user["id"]) >= MAX_FAVORITES_PER_USER:
        raise HTTPException(
            status_code=400,
            detail=f"收藏数量已达上限（{MAX_FAVORITES_PER_USER}），请先清理部分收藏",
        )

    # B7-3：校验关联目标存在与归属。
    if request.item_id:
        _validate_favorite_target(request.item_type, request.item_id, current_user["id"],
                                  current_user.get("role", "user"), db)
        existing = storage.get_favorite_by_item(current_user["id"], request.item_type, request.item_id)
        if existing:
            return {"success": True, "favorited": True, "favorite": _to_response(existing)}

    fav = storage.create_favorite(
        user_id=current_user["id"],
        item_type=request.item_type,
        item_id=request.item_id,
        title=(request.title or "")[:200],
        content=request.content,
        meta=request.metadata,
    )
    return {"success": True, "favorited": True, "favorite": _to_response(fav)}


@router.get("", response_model=List[dict])
def list_favorites(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    item_type: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    storage = StorageService(db)
    return [_to_response(f) for f in storage.get_favorites(
        current_user["id"], item_type=item_type, skip=skip, limit=limit)]


@router.get("/check")
def check_favorite(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    item_type: str = Query(...),
    item_id: str = Query(...),
):
    storage = StorageService(db)
    fav = storage.get_favorite_by_item(current_user["id"], item_type, item_id)
    return {
        "favorited": bool(fav),
        "favorite_id": fav.id if fav else None,
    }


@router.delete("/{favorite_id}")
def delete_favorite(
    favorite_id: str,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    if not storage.delete_favorite(favorite_id, current_user["id"]):
        raise HTTPException(status_code=404, detail="收藏不存在")
    return {"success": True}
