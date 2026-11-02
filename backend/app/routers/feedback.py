from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user, require_role
from app.services.storage_service import StorageService
from app.utils import to_iso

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

FEEDBACK_CATEGORIES = {"accuracy", "completeness", "relevance", "helpfulness", "judgement_error", "outdated"}
FEEDBACK_STATUSES = {"submitted", "reviewing", "resolved"}
# B7-6：明确状态转换矩阵，禁止绕过审批链的非法跳转。
_ALLOWED_TRANSITIONS = {
    "submitted": {"reviewing", "resolved"},
    "reviewing": {"submitted", "resolved"},
    "resolved": {"reviewing"},
}


class FeedbackCreate(BaseModel):
    message_id: Optional[str] = Field(default=None, max_length=36)
    session_id: Optional[str] = Field(default=None, max_length=36)
    rating: int  # 1-5，在路由内校验
    category: str = Field(default="helpfulness", max_length=50)
    comment: Optional[str] = Field(default="", max_length=2000)


class FeedbackUpdate(BaseModel):
    status: Optional[str] = None
    reply: Optional[str] = Field(default=None, max_length=5000)
    # B7-6：可选乐观锁，携带旧版本号时若已被他人处理则返回 409。
    expected_version: Optional[int] = Field(default=None, ge=1)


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
        "version": feedback.version or 1,
        "history": (feedback.meta or {}).get("history", []),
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
    # B7-9：先按授权范围解析消息/会话，任何不存在或不属于当前用户的情况都返回
    # 同一条错误，避免通过错误差异探测 message_id 是否存在。
    association_error = HTTPException(status_code=404, detail="反馈关联的消息或会话不存在")
    if request.message_id:
        message = storage.get_message(request.message_id)
        session = storage.get_session(message.session_id) if message else None
        if (not message or not session or session.user_id != current_user["id"]
                or (request.session_id and request.session_id != message.session_id)):
            raise association_error
        request.session_id = message.session_id
    elif request.session_id:
        session = storage.get_session(request.session_id)
        if not session or session.user_id != current_user["id"]:
            raise association_error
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
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    storage = StorageService(db)
    # B7-4：数据库层按用户过滤 + 分页，不再全表加载后用 Python 过滤。
    items = storage.get_feedback_list(user_id=current_user["id"], skip=skip, limit=limit)
    return [_to_response(f) for f in items]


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
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    feedback = storage.get_feedback(feedback_id)
    if not feedback:
        raise HTTPException(status_code=404, detail="反馈不存在")

    # B7-6：乐观锁，防止多人基于旧页面互相覆盖。
    if request.expected_version is not None and feedback.version != request.expected_version:
        raise HTTPException(status_code=409, detail="反馈已被其他人处理，请刷新后重试")

    # B7-6：状态转换矩阵校验。
    if request.status is not None:
        if request.status not in FEEDBACK_STATUSES:
            raise HTTPException(status_code=400, detail="无效的反馈状态")
        current_status = feedback.status or "submitted"
        if request.status != current_status and request.status not in _ALLOWED_TRANSITIONS.get(current_status, set()):
            raise HTTPException(
                status_code=400,
                detail=f"不允许从 {current_status} 转换到 {request.status}",
            )

    updated = storage.update_feedback(
        feedback_id,
        expected_version=feedback.version,
        changed_by=current_user["id"],
        status=request.status,
        reply=request.reply,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="反馈已被其他人处理，请刷新后重试")
    return {"success": True, "feedback": _to_response(updated)}
