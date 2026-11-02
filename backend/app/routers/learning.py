"""Consent, human review, personal memory and versioned dataset preparation."""
import hashlib
import json
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Feedback, Knowledge, KnowledgeVersion, LearningSample, User
from app.routers.auth import get_current_active_user, require_role
from app.services.continuous_learning import dataset_bundle, owned_image, sample_response
from app.services.storage_service import StorageService
from app.utils import validate_source_url

router = APIRouter(prefix='/api/learning', tags=['continuous-learning'])
Reviewer = Annotated[dict, Depends(require_role(['expert', 'admin']))]
Actor = Annotated[dict, Depends(get_current_active_user)]
Database = Annotated[Session, Depends(get_db)]


class MemoryInput(BaseModel):
    enabled: bool = False
    region: str = Field(default='', max_length=80)
    crops: list[str] = Field(default_factory=list, max_length=12)
    detail: Literal['brief', 'normal', 'detailed'] = 'normal'

    @field_validator('crops')
    @classmethod
    def bounded_crops(cls, value):
        if any(not crop.strip() or len(crop) > 40 for crop in value):
            raise ValueError('每个作物名称需为1～40字')
        return list(dict.fromkeys(crop.strip() for crop in value))


def lock_user(db, user_id):
    db.execute(update(User).where(User.id == user_id).values(id=User.id))


@router.get('/memory')
def read_memory(user: Actor, db: Database):
    value = StorageService(db).get_user_settings(user['id']).get('learning_memory', {})
    try:
        return MemoryInput.model_validate(value).model_dump()
    except ValueError:
        return MemoryInput().model_dump()


@router.put('/memory')
def save_memory(body: MemoryInput, user: Actor, db: Database):
    lock_user(db, user['id'])
    values = dict(StorageService(db).get_user_settings(user['id']) or {})
    values['learning_memory'] = body.model_dump()
    StorageService(db).update_user_settings(user['id'], values)
    return body.model_dump()


@router.delete('/memory')
def clear_memory(user: Actor, db: Database):
    lock_user(db, user['id'])
    values = dict(StorageService(db).get_user_settings(user['id']) or {})
    values.pop('learning_memory', None)
    StorageService(db).update_user_settings(user['id'], values)
    return {'success': True}


class SampleInput(BaseModel):
    kind: Literal['text', 'image']
    question: str = Field(min_length=1, max_length=4000)
    proposed_answer: str = Field(default='', max_length=10000)
    file_id: str | None = Field(default=None, max_length=36)
    feedback_id: str | None = Field(default=None, max_length=36)
    consent: bool = False


@router.post('/samples')
def submit_sample(body: SampleInput, user: Actor, db: Database):
    priority = 80 if body.kind == 'image' else 50
    if not body.consent:
        raise HTTPException(400, '请先授权专家查看并用于知识或训练数据改进')
    if not body.question.strip():
        raise HTTPException(400, '请填写问题或图片说明')
    if body.kind == 'image':
        owned_image(db, body.file_id, user['id'])
        key = 'image:' + str(body.file_id)
    else:
        if body.file_id:
            raise HTTPException(400, '文字样本不能关联图片文件')
        if body.feedback_id:
            feedback = db.query(Feedback).filter_by(id=body.feedback_id, user_id=user['id']).first()
            if not feedback:
                raise HTTPException(404, '反馈不存在')
            key = 'feedback:' + feedback.id
            priority = 100 if feedback.rating <= 2 or feedback.category in ('judgement_error', 'accuracy', 'outdated') else 50
        else:
            key = 'text:' + hashlib.sha256((body.question.strip() + '\n' + body.proposed_answer.strip()).encode()).hexdigest()
    lock_user(db, user['id'])
    existing = db.query(LearningSample).filter_by(user_id=user['id'], source_key=key).first()
    if existing:
        db.rollback()
        return sample_response(existing)
    if db.query(LearningSample).filter_by(user_id=user['id']).count() >= 500:
        db.rollback()
        raise HTTPException(429, '学习样本数量已达上限，请先处理现有样本')
    row = LearningSample(id=str(uuid.uuid4()), user_id=user['id'], source_key=key,
        kind=body.kind, question=body.question.strip(), proposed_answer=body.proposed_answer,
        file_id=body.file_id, consent=True, status='pending', version=1, priority=priority)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        row = db.query(LearningSample).filter_by(user_id=user['id'], source_key=key).one()
    return sample_response(row)


@router.get('/samples/me')
def my_samples(user: Actor, db: Database, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    rows = db.query(LearningSample).filter_by(user_id=user['id']).order_by(
        LearningSample.created_at.desc(), LearningSample.id).offset(skip).limit(limit).all()
    return [sample_response(row) for row in rows]


@router.get('/review')
def review_queue(user: Reviewer, db: Database, status: Literal['pending', 'approved', 'rejected'] = 'pending',
                 skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    rows = db.query(LearningSample).filter_by(status=status, consent=True).order_by(
        LearningSample.priority.desc(), LearningSample.created_at, LearningSample.id).offset(skip).limit(limit).all()
    return [sample_response(row) for row in rows]


class ReviewInput(BaseModel):
    expected_version: int = Field(ge=1)
    decision: Literal['approved', 'rejected']
    question: str = Field(default='', max_length=4000)
    corrected_answer: str = Field(default='', max_length=20000)
    crop: str = Field(default='', max_length=100)
    disease: str = Field(default='', max_length=100)
    source_url: str = Field(default='', max_length=500)
    privacy_checked: bool = False
    note: str = Field(default='', max_length=2000)

    @field_validator('source_url')
    @classmethod
    def safe_source(cls, value):
        return validate_source_url(value)


@router.post('/samples/{sample_id}/review')
def review_sample(sample_id: str, body: ReviewInput, user: Reviewer, db: Database):
    row = db.get(LearningSample, sample_id)
    if not row or not row.consent:
        raise HTTPException(404, '样本不存在或授权已撤回')
    if row.status != 'pending' or row.version != body.expected_version:
        raise HTTPException(409, '样本已处理或已变化，请刷新')
    if body.decision == 'approved':
        if not body.privacy_checked:
            raise HTTPException(400, '通过前需确认已去除个人信息并核实使用权')
        if row.kind == 'text' and not (body.question.strip() and body.corrected_answer.strip() and body.source_url.strip()):
            raise HTTPException(400, '文字样本通过前需填写脱敏问题、核准答案和依据链接')
        if row.kind == 'image':
            owned_image(db, row.file_id, row.user_id)
            if not (body.crop.strip() and body.disease.strip()) or '|' in body.crop + body.disease:
                raise HTTPException(400, '请填写核准的作物和病虫害标签，不得包含分隔符')
    changes = {'status': body.decision, 'version': body.expected_version + 1,
        'reviewer_id': user['id'], 'review_note': body.note, 'privacy_checked': body.privacy_checked,
        'corrected_answer': body.corrected_answer.strip(), 'crop': body.crop.strip(),
        'disease': body.disease.strip(), 'source_url': body.source_url,
        'updated_at': datetime.utcnow()}
    if body.question.strip():
        changes['question'] = body.question.strip()
    changed = db.execute(update(LearningSample).where(LearningSample.id == sample_id,
        LearningSample.status == 'pending', LearningSample.consent.is_(True),
        LearningSample.version == body.expected_version).values(**changes)).rowcount
    if changed != 1:
        db.rollback()
        raise HTTPException(409, '样本已变化，请刷新')
    if body.decision == 'approved' and row.kind == 'text':
        knowledge_id = str(uuid.uuid4())
        db.add(Knowledge(id=knowledge_id, title=body.question.strip()[:200],
            content=body.corrected_answer.strip(), category='general', crop=body.crop.strip(),
            pest_disease=body.disease.strip(), source='专家审核学习样本', source_url=body.source_url,
            created_by=user['id'], status='draft', version=1))
        db.flush()
        db.execute(update(LearningSample).where(LearningSample.id == sample_id).values(knowledge_id=knowledge_id))
    db.commit()
    db.expire_all()
    return sample_response(db.get(LearningSample, sample_id))


@router.delete('/samples/{sample_id}')
def withdraw_sample(sample_id: str, user: Actor, db: Database):
    row = db.query(LearningSample).filter_by(id=sample_id, user_id=user['id']).first()
    if not row:
        raise HTTPException(404, '样本不存在')
    if row.status == 'withdrawn':
        return {'success': True, 'message': '授权已撤回'}
    knowledge_id = row.knowledge_id
    changed = db.execute(update(LearningSample).where(LearningSample.id == sample_id,
        LearningSample.version == row.version).values(consent=False, status='withdrawn',
            version=row.version + 1, updated_at=datetime.utcnow())).rowcount
    if changed != 1:
        db.rollback()
        raise HTTPException(409, '样本已变化，请刷新')
    if knowledge_id:
        knowledge = db.get(Knowledge, knowledge_id)
        if knowledge:
            previous_version = knowledge.version
            snapshot = {name: getattr(knowledge, name) for name in (
                'title', 'content', 'category', 'crop', 'pest_disease', 'source',
                'source_url', 'author', 'status')}
            changed = db.execute(update(Knowledge).where(Knowledge.id == knowledge_id,
                Knowledge.version == previous_version).values(status='archived',
                    version=previous_version + 1, updated_at=datetime.utcnow())).rowcount
            if changed != 1:
                db.rollback()
                raise HTTPException(409, '关联知识已变化，请刷新后重试')
            db.add(KnowledgeVersion(id=str(uuid.uuid4()), knowledge_id=knowledge_id,
                version=previous_version, changed_by=user['id'], **snapshot))
    db.commit()
    if knowledge_id:
        from app.routers.knowledge import _sync_knowledge_index
        _sync_knowledge_index(knowledge_id, db, deleted=True)
    return {'success': True, 'message': '已撤回，后续导出不再包含；已下载副本需由持有人删除或重新导出'}


@router.get('/datasets/{kind}')
def export_dataset(kind: Literal['text', 'image'], user: Reviewer, db: Database):
    content, count = dataset_bundle(db, kind)
    return Response(content, media_type='application/zip', headers={
        'Content-Disposition': f'attachment; filename="reviewed-{kind}.zip"',
        'X-Sample-Count': str(count), 'Cache-Control': 'no-store'})


@router.get('/stats')
def learning_stats(user: Actor, db: Database):
    query = db.query(LearningSample.status, func.count(LearningSample.id))
    if user['role'] not in ('expert', 'admin'):
        query = query.filter(LearningSample.user_id == user['id'])
    return {'counts': dict(query.group_by(LearningSample.status).all()),
            'mode': 'human_reviewed_updates', 'automatic_training': False}


@router.get('/index-health')
def index_health(user: Reviewer, db: Database):
    from pathlib import Path
    from app.services.rag.indexer import DEFAULT_PERSIST_DIR
    from app.services.rag.vector_store import active_directory
    document_file = Path(active_directory(DEFAULT_PERSIST_DIR)) / 'documents.jsonl'
    versions = set()
    if document_file.exists():
        with document_file.open(encoding='utf-8') as source:
            for line in source:
                if line.strip():
                    metadata = json.loads(line).get('metadata') or {}
                    if metadata.get('status') == 'published' and metadata.get('knowledge_id'):
                        versions.add((metadata['knowledge_id'], metadata.get('version')))
    rows = db.query(Knowledge.id, Knowledge.title, Knowledge.version).filter(Knowledge.status == 'published').all()
    pending = [{'id': row.id, 'title': row.title, 'version': row.version}
               for row in rows if (row.id, row.version) not in versions]
    return {'published': len(rows), 'ready': len(rows) - len(pending),
            'pending': len(pending), 'items': pending[:100],
            'note': '只读检查；旧版、缺失索引需要管理员重试同步。同步会消耗CPU与内存，不自动批量执行。'}


@router.post('/index-retry/{knowledge_id}')
def index_retry(knowledge_id: str, user: Annotated[dict, Depends(require_role(['admin']))], db: Database):
    from app.services.agri_tools import charge_tool_request, tool_slot
    from app.routers.knowledge import _sync_knowledge_index
    row = db.get(Knowledge, knowledge_id)
    if not row or row.status != 'published':
        raise HTTPException(404, '已发布知识不存在')
    charge_tool_request('index:' + user['id'])
    with tool_slot():
        status = _sync_knowledge_index(row, db)
    return {'success': status == 'upsert', 'index_status': status}


@router.get('/capabilities')
def capabilities(user: Actor):
    from app.config import settings
    return {'memory': True, 'reviewed_learning': True,
            'weather': settings.AGRI_WEATHER_ENABLED,
            'web_search': bool(settings.AGRI_WEB_SEARCH_KEY),
            'plant_vision_configured': bool(settings.OLLAMA_VISION_MODEL.strip()),
            'automatic_training': False, 'automatic_model_deployment': False}


class WeatherInput(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


@router.post('/tools/weather')
def weather_tool(body: WeatherInput, user: Actor):
    from app.services.agri_tools import weather, charge_tool_request
    charge_tool_request(user['id'])
    return weather(body.latitude, body.longitude)


class SearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=100)


@router.post('/tools/search')
def search_tool(body: SearchInput, user: Actor):
    from app.services.agri_tools import search_sources, charge_tool_request
    charge_tool_request(user['id'])
    return search_sources(body.query)


class PlantInput(BaseModel):
    file_id: str = Field(min_length=1, max_length=36)


@router.post('/tools/plant')
def plant_tool(body: PlantInput, user: Actor, db: Database):
    from app.services.agri_tools import identify_plant, charge_tool_request
    charge_tool_request(user['id'])
    _, path = owned_image(db, body.file_id, user['id'])
    return identify_plant(path)


@router.get('/samples/{sample_id}/image')
def review_image(sample_id: str, user: Reviewer, db: Database):
    from fastapi.responses import FileResponse
    row = db.get(LearningSample, sample_id)
    if not row or row.kind != 'image' or not row.consent or row.status == 'withdrawn':
        raise HTTPException(404, '图片不存在或授权已撤回')
    file, path = owned_image(db, row.file_id, row.user_id)
    return FileResponse(path, media_type=file.file_type, headers={'Cache-Control': 'no-store'})
