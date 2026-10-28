from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user, require_role
from app.services.storage_service import StorageService
from app.utils import to_iso

router = APIRouter(prefix="/api/expert", tags=["expert"])


class ReviewRequest(BaseModel):
    final_diagnosis: str
    treatment_advice: Optional[str] = ""
    prevention_advice: Optional[str] = ""
    expert_notes: Optional[str] = ""
    create_case: bool = True


class CaseCreate(BaseModel):
    question: str = ""
    crop: str = ""
    symptoms: List[str] = []
    images: List[str] = []
    ai_diagnosis: str = ""
    expert_diagnosis: str = ""
    final_result: str = ""
    treatment_result: str = ""
    status: str = "draft"
    # 小程序友好别名（与上面字段功能相同，优先使用）
    diagnosis: Optional[str] = None
    treatment_advice: Optional[str] = None


class CaseUpdate(BaseModel):
    question: Optional[str] = None
    crop: Optional[str] = None
    symptoms: Optional[List[str]] = None
    ai_diagnosis: Optional[str] = None
    expert_diagnosis: Optional[str] = None
    final_result: Optional[str] = None
    treatment_result: Optional[str] = None
    status: Optional[str] = None
    diagnosis: Optional[str] = None
    treatment_advice: Optional[str] = None


def _diagnosis_to_response(d) -> dict:
    return {
        "id": d.id,
        "session_id": d.session_id,
        "user_id": d.user_id,
        "crop": d.crop,
        "symptoms": d.symptoms or [],
        "images": d.images or [],
        "image_analysis": d.image_analysis or {},
        "candidate_diseases": d.candidate_diseases or [],
        "final_diagnosis": d.final_diagnosis,
        "confidence": d.confidence,
        "treatment_advice": d.treatment_advice,
        "prevention_advice": d.prevention_advice,
        "status": d.status,
        "expert_reviewed": d.expert_reviewed,
        "expert_notes": d.expert_notes,
        "created_at": to_iso(d.created_at),
        "updated_at": to_iso(d.updated_at),
    }


def _case_to_response(c) -> dict:
    return {
        "id": c.id,
        "source_diagnosis_id": c.source_diagnosis_id,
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


@router.get("/pending", dependencies=[Depends(require_role(["expert", "admin"]))])
def list_pending(
    db: Annotated[Session, Depends(get_db)],
    status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    storage = StorageService(db)
    diagnoses = storage.get_diagnoses(status=status, expert_reviewed=False, skip=skip, limit=limit)
    return [_diagnosis_to_response(d) for d in diagnoses]


@router.post("/review/{diagnosis_id}", dependencies=[Depends(require_role(["expert", "admin"]))])
def review_diagnosis(
    diagnosis_id: str,
    request: ReviewRequest,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    diagnosis = storage.get_diagnosis(diagnosis_id)
    if not diagnosis:
        raise HTTPException(status_code=404, detail="诊断记录不存在")

    updated = storage.update_diagnosis(
        diagnosis_id,
        final_diagnosis=request.final_diagnosis,
        treatment_advice=request.treatment_advice,
        prevention_advice=request.prevention_advice,
        expert_notes=request.expert_notes,
        expert_reviewed=True,
        expert_id=current_user["id"],
        status="reviewed",
    )

    case = None
    if request.create_case:
        case = storage.create_case(
            source_diagnosis_id=diagnosis_id,
            question="；".join(diagnosis.symptoms or []),
            crop=diagnosis.crop,
            images=diagnosis.images or [],
            symptoms=diagnosis.symptoms or [],
            ai_diagnosis=diagnosis.final_diagnosis,
            expert_diagnosis=request.final_diagnosis,
            final_result=request.final_diagnosis,
            treatment_result=request.treatment_advice,
            status="published",
            created_by=current_user["id"],
        )
        storage.add_log(
            "info", "expert",
            f"专家审核诊断 {diagnosis_id} 并生成案例",
            {"case_id": case.id},
            user_id=current_user["id"],
        )

    return {
        "success": True,
        "diagnosis": _diagnosis_to_response(updated),
        "case": _case_to_response(case) if case else None,
    }


@router.get("/cases", dependencies=[Depends(require_role(["expert", "admin"]))])
def list_cases(
    db: Annotated[Session, Depends(get_db)],
    status: Optional[str] = Query(None),
    crop: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    storage = StorageService(db)
    return [_case_to_response(c) for c in storage.get_cases(status=status, crop=crop, skip=skip, limit=limit)]


@router.post("/cases", dependencies=[Depends(require_role(["expert", "admin"]))])
def create_case(
    request: CaseCreate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    expert_diag = request.expert_diagnosis or request.diagnosis or ""
    treatment = request.treatment_result or request.treatment_advice or ""
    final = request.final_result or expert_diag
    case = storage.create_case(
        question=request.question,
        crop=request.crop,
        symptoms=request.symptoms,
        images=request.images,
        ai_diagnosis=request.ai_diagnosis,
        expert_diagnosis=expert_diag,
        final_result=final,
        treatment_result=treatment,
        status=request.status,
        created_by=current_user["id"],
    )
    return {"success": True, "case": _case_to_response(case)}


@router.put("/cases/{case_id}", dependencies=[Depends(require_role(["expert", "admin"]))])
def update_case(
    case_id: str,
    request: CaseUpdate,
    db: Annotated[Session, Depends(get_db)],
):
    storage = StorageService(db)
    case = storage.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="案例不存在")

    payload = request.model_dump(exclude_unset=True)
    if payload.get("diagnosis"):
        payload.setdefault("expert_diagnosis", payload["diagnosis"])
        payload.pop("diagnosis", None)
    if payload.get("treatment_advice"):
        payload.setdefault("treatment_result", payload["treatment_advice"])
        payload.pop("treatment_advice", None)

    updated = storage.update_case(case_id, **payload)
    return {"success": True, "case": _case_to_response(updated)}


@router.delete("/cases/{case_id}", dependencies=[Depends(require_role(["admin"]))])
def delete_case(case_id: str, db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    if not storage.delete_case(case_id):
        raise HTTPException(status_code=404, detail="案例不存在")
    return {"success": True}
