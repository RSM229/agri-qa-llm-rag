from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user, require_phone_verified
from app.services.storage_service import StorageService
from app.utils import to_iso

router = APIRouter(prefix="/api/favorites", tags=["favorites"])

ALLOWED_TYPES = {"message", "knowledge", "diagnosis"}


class FavoriteCreate(BaseModel):
    item_type: str
    item_id: Optional[str] = None
    title: Optional[str] = ""
    content: Optional[str] = ""
    metadata: dict = {}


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


@router.post("")
def create_favorite(
    request: FavoriteCreate,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    if request.item_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"item_type 需为 {ALLOWED_TYPES}")

    storage = StorageService(db)
    if request.item_id:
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
):
    storage = StorageService(db)
    return [_to_response(f) for f in storage.get_favorites(current_user["id"], item_type=item_type)]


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
