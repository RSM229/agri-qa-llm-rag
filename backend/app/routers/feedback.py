from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user, require_role
from app.services.storage_service import StorageService
from app.utils import to_iso

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

FEEDBACK_CATEGORIES = {"accuracy", "completeness", "relevance", "helpfulness", "judgement_error", "outdated"}


class FeedbackCreate(BaseModel):
    message_id: Optional[str] = None
    session_id: Optional[str] = None
    rating: int  # 1-5
    category: str = "helpfulness"
    comment: Optional[str] = ""


class FeedbackUpdate(BaseModel):
    status: str
    reply: Optional[str] = ""


def _to_response(feedback) -> dict:
    return {
        "id": feedback.id,
        "message_id": feedback.message_id,
        "session_id": feedback.session_id,
        "user_id": feedback.user_id,
        "rating": feedback.rating,
        "category": feedback.category,
        "comment": feedback.comment,
        "status": feedback.status or "submitted",
        "reply": feedback.reply or "",
        "created_at": to_iso(feedback.created_at),
        "updated_at": to_iso(feedback.updated_at),
    }


@router.post("")
def create_feedback(
    request: FeedbackCreate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    if not (1 <= request.rating <= 5):
        raise HTTPException(status_code=400, detail="评分需在1-5之间")
    if request.category not in FEEDBACK_CATEGORIES:
        request.category = "helpfulness"

    storage = StorageService(db)
    feedback = storage.create_feedback(
        message_id=request.message_id,
        session_id=request.session_id,
        user_id=current_user["id"],
        rating=request.rating,
        category=request.category,
        comment=request.comment or "",
    )
    return {"success": True, "feedback": _to_response(feedback)}


@router.get("/me", response_model=List[dict])
def list_my_feedback(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    items = storage.get_feedback_list()
    return [_to_response(f) for f in items if f.user_id == current_user["id"]]


@router.get("", response_model=List[dict], dependencies=[Depends(require_role(["expert", "admin"]))])
def list_feedback(
    db: Annotated[Session, Depends(get_db)],
    session_id: Optional[str] = Query(None),
):
    storage = StorageService(db)
    return [_to_response(f) for f in storage.get_feedback_list(session_id=session_id)]


@router.get("/stats", dependencies=[Depends(require_role(["expert", "admin"]))])
def feedback_stats(db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    items = storage.get_feedback_list()
    by_category: dict = {}
    by_rating: dict = {}
    negative = 0
    for f in items:
        by_category[f.category] = by_category.get(f.category, 0) + 1
        by_rating[str(f.rating)] = by_rating.get(str(f.rating), 0) + 1
        if f.rating <= 2:
            negative += 1
    total = len(items)
    avg = round(sum(f.rating for f in items) / total, 2) if total else 0
    return {
        "total": total,
        "average_rating": avg,
        "negative_count": negative,
        "by_category": by_category,
        "by_rating": by_rating,
    }


@router.put("/{feedback_id}", dependencies=[Depends(require_role(["expert", "admin"]))])
def update_feedback(
    feedback_id: str,
    request: FeedbackUpdate,
    db: Annotated[Session, Depends(get_db)],
):
    if request.status not in {"submitted", "reviewing", "resolved"}:
        raise HTTPException(status_code=400, detail="无效的反馈状态")
    updated = StorageService(db).update_feedback(
        feedback_id, status=request.status, reply=request.reply or ""
    )
    if not updated:
        raise HTTPException(status_code=404, detail="反馈不存在")
    return {"success": True, "feedback": _to_response(updated)}
