from typing import Annotated, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError, OperationalError
import uuid
from app.models.db_models import Diagnosis, CaseRecord, SystemLog
from app.database import get_db
from app.routers.auth import get_current_active_user, require_role
from app.services.storage_service import StorageService
from app.utils import to_iso

router = APIRouter(prefix="/api/expert", tags=["expert"])


class ReviewRequest(BaseModel):
    expected_version: int = Field(ge=1)
    final_diagnosis: str = Field(min_length=1, max_length=12000)
    treatment_advice: Optional[str] = Field("", max_length=12000)
    prevention_advice: Optional[str] = Field("", max_length=12000)
    expert_notes: Optional[str] = Field("", max_length=12000)
    create_case: bool = False
    public_question: str = Field("", max_length=6000)
    publication_confirmed: bool = False

    @field_validator("final_diagnosis", "treatment_advice", "prevention_advice", "expert_notes")
    @classmethod
    def validate_text(cls, value, info):
        value = (value or "").strip()
        if (info.field_name == "final_diagnosis" and not value) or len(value) > 12000:
            raise ValueError("审核文本不能为空且不得超过12000字")
        return value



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


class OrphanRevision(BaseModel):
    revision_note: str = Field(min_length=1, max_length=2000)
    final_result: str = Field(min_length=1, max_length=12000)
    treatment_result: str = Field("", max_length=12000)
    question: str = Field(min_length=1, max_length=6000)
    publication_confirmed: bool = False

    @field_validator("revision_note", "final_result", "question")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("请输入非空修订内容和原因")
        return value.strip()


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
        "version": d.version,
        "conditions": d.conditions, "medications": d.medications,
        "expert_id": d.expert_id,
        "questions": d.questions or [], "round": d.round,
    }


def _case_to_response(c) -> dict:
    return {
        "id": c.id,
        "source_diagnosis_id": c.source_diagnosis_id,
        "review_key": c.review_key,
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


@router.get("/diagnoses/{diagnosis_id}", dependencies=[Depends(require_role(["expert", "admin"]))])
def get_review_diagnosis(diagnosis_id: str, db: Annotated[Session, Depends(get_db)]):
    diagnosis = db.query(Diagnosis).filter(Diagnosis.id == diagnosis_id).first()
    if diagnosis is None:
        raise HTTPException(status_code=404, detail="诊断记录不存在")
    result = _diagnosis_to_response(diagnosis)
    result["review_history"] = [{"reviewer_id": log.user_id, "created_at": to_iso(log.created_at),
        **(log.details or {})} for log in db.query(SystemLog).filter(
            SystemLog.module == "expert", SystemLog.message == f"专家审核诊断 {diagnosis_id}").order_by(SystemLog.created_at).all()]
    return result


@router.post("/review/{diagnosis_id}", dependencies=[Depends(require_role(["expert", "admin"]))])
def review_diagnosis(
    diagnosis_id: str,
    request: ReviewRequest,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    diagnosis = db.query(Diagnosis).filter(Diagnosis.id == diagnosis_id).with_for_update().first()
    if not diagnosis:
        raise HTTPException(status_code=404, detail="诊断记录不存在")

    if diagnosis.status not in ("completed", "reviewed", "inconclusive"):
        raise HTTPException(status_code=409, detail="诊断尚未完成，暂不可复核")
    if request.create_case and (not request.publication_confirmed or not request.public_question.strip()):
        raise HTTPException(status_code=422, detail="发布需确认授权、脱敏结论并填写公开问题；原始症状和图片不会公开")
    before = _diagnosis_to_response(diagnosis)
    try:
        claimed = db.query(Diagnosis).filter(Diagnosis.id == diagnosis_id,
                    Diagnosis.version == request.expected_version,
                    Diagnosis.task_token.is_(None)).update(
                        {Diagnosis.version: Diagnosis.version + 1}, synchronize_session=False)
    except OperationalError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="审核状态发生变化，请刷新后重试") from exc
    if not claimed:
        db.rollback()
        raise HTTPException(status_code=409, detail="诊断版本已变化或正在生成，请刷新后重新审核")
    db.refresh(diagnosis)
    if diagnosis.ai_diagnosis is None:
        diagnosis.ai_diagnosis = "" if diagnosis.expert_reviewed else (diagnosis.final_diagnosis or "")
    diagnosis.final_diagnosis = request.final_diagnosis
    diagnosis.treatment_advice = request.treatment_advice
    diagnosis.prevention_advice = request.prevention_advice
    diagnosis.expert_notes = request.expert_notes
    diagnosis.expert_reviewed = True
    diagnosis.expert_id = current_user["id"]
    diagnosis.status = "reviewed"
    diagnosis.task_token = None
    diagnosis.task_started_at = None
    case = db.query(CaseRecord).filter(or_(CaseRecord.review_key == diagnosis_id,
                       CaseRecord.source_diagnosis_id == diagnosis_id)).order_by(CaseRecord.created_at).first()
    if request.create_case or case is not None:
        if case is None:
            case = CaseRecord(id=str(uuid.uuid4()), source_diagnosis_id=diagnosis_id,
                              created_by=current_user["id"])
            db.add(case)
        case.review_key = diagnosis_id
        if request.create_case:
            case.question = request.public_question.strip()
        case.crop, case.images, case.symptoms = diagnosis.crop, [], []
        case.ai_diagnosis = ""
        case.expert_diagnosis = case.final_result = request.final_diagnosis
        case.treatment_result = request.treatment_advice
        case.status = "published" if request.create_case else "draft"
    db.info['diagnosis_transaction'] = True
    try:
        StorageService(db).add_message(diagnosis.session_id, "assistant",
            f"专家已复核本诊断（版本 {diagnosis.version}），此前 AI 报告请以本次复核为准。\n"
            + request.final_diagnosis + "\n" + request.treatment_advice + "\n" + request.prevention_advice,
            message_type="diagnosis", metadata={"diagnosis_id": diagnosis_id,
                "review_version": diagnosis.version, "supersedes_version": request.expected_version})
    finally:
        db.info.pop('diagnosis_transaction', None)
    db.add(SystemLog(id=str(uuid.uuid4()), level="info", module="expert",
                    message=f"专家审核诊断 {diagnosis_id}", user_id=current_user["id"],
                    details={"before": before, "after": _diagnosis_to_response(diagnosis),
                             "reviewer_id": current_user["id"],
                             "publication_confirmed": request.publication_confirmed,
                             "evidence_version": request.expected_version}))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="审核状态发生变化，请刷新后重试") from exc

    return {
        "success": True,
        "diagnosis": _diagnosis_to_response(diagnosis),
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
    if (case.source_diagnosis_id or case.review_key) and payload.get("status") == "published":
        raise HTTPException(status_code=409, detail="来源案例发布需通过复核或独立修订确认授权与脱敏")
    if (case.source_diagnosis_id or case.review_key) and any(key != "status" for key in payload):
        raise HTTPException(status_code=409, detail="来源诊断案例请通过专家复核修改结论，避免与诊断记录不一致")
    if payload.get("diagnosis"):
        payload.setdefault("expert_diagnosis", payload["diagnosis"])
        payload.pop("diagnosis", None)
    if payload.get("treatment_advice"):
        payload.setdefault("treatment_result", payload["treatment_advice"])
        payload.pop("treatment_advice", None)

    updated = storage.update_case(case_id, **payload)
    return {"success": True, "case": _case_to_response(updated)}


@router.post("/cases/{case_id}/revise", dependencies=[Depends(require_role(["expert", "admin"]))])
def revise_orphan_case(case_id: str, request: OrphanRevision,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]):
    case = db.query(CaseRecord).filter(CaseRecord.id == case_id).with_for_update().first()
    if not case:
        raise HTTPException(status_code=404, detail="案例不存在")
    if not case.review_key or case.source_diagnosis_id:
        raise HTTPException(status_code=409, detail="仅来源已删除的案例可独立修订")
    before = _case_to_response(case)
    case.question = request.question
    case.expert_diagnosis = case.final_result = request.final_result
    case.treatment_result = request.treatment_result
    case.images, case.symptoms, case.ai_diagnosis = [], [], ""
    case.status = "published" if request.publication_confirmed else "draft"
    db.add(SystemLog(id=str(uuid.uuid4()), level="info", module="expert_case",
        message=f"独立修订来源案例 {case_id}", user_id=current_user["id"],
        details={"reviewer_id": current_user["id"], "source_key": case.review_key,
                 "revision_note": request.revision_note, "before": before, "after": _case_to_response(case)}))
    db.commit()
    return {"success": True, "case": _case_to_response(case)}


@router.delete("/cases/{case_id}", dependencies=[Depends(require_role(["admin"]))])
def delete_case(case_id: str, db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    if not storage.delete_case(case_id):
        raise HTTPException(status_code=404, detail="案例不存在")
    return {"success": True}
