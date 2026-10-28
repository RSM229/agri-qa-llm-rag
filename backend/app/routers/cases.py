from typing import Annotated, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_optional_user
from app.services.storage_service import StorageService
from app.utils import to_iso

router = APIRouter(prefix="/api/cases", tags=["cases"])


def _to_response(c) -> dict:
    return {
        "id": c.id,
        "question": c.question,
        "crop": c.crop,
        "symptoms": c.symptoms or [],
        "images": c.images or [],
        "ai_diagnosis": c.ai_diagnosis,
        "expert_diagnosis": c.expert_diagnosis,
        "final_result": c.final_result,
        "treatment_result": c.treatment_result,
        "status": c.status,
        "created_at": to_iso(c.created_at),
        "updated_at": to_iso(c.updated_at),
    }


@router.get("")
def list_public_cases(
    current_user: Annotated[Optional[dict], Depends(get_optional_user)],
    db: Annotated[Session, Depends(get_db)],
    crop: Optional[str] = Query(None),
    # 公开端点，匿名可访问：必须限制分页上限，否则可一次拉走全表
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
):
    storage = StorageService(db)
    cases = storage.get_cases(status="published", crop=crop, skip=skip, limit=limit)
    return [_to_response(c) for c in cases]


@router.get("/{case_id}")
def get_public_case(
    case_id: str,
    current_user: Annotated[Optional[dict], Depends(get_optional_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    case = storage.get_case(case_id)
    if not case or case.status != "published":
        raise HTTPException(status_code=404, detail="案例不存在")
    return _to_response(case)
