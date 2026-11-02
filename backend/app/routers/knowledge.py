import logging
from typing import Annotated, List, Optional, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import update as sa_update
from sqlalchemy.orm import Session
from app.database import get_db
from app.config import settings
from starlette.concurrency import run_in_threadpool
from app.routers.auth import get_current_active_user, get_optional_user, require_role
from app.services.storage_service import StorageService
from app.services.rag.ingest import KnowledgeImporter, import_directory
from app.models.db_models import Knowledge
from app.utils import read_upload_capped, to_iso, validate_source_url

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
logger = logging.getLogger(__name__)


def _sync_knowledge_index(item_or_id, db=None, deleted: bool = False) -> str:
    """让在线向量索引与数据库行保持一致（尽力而为，不阻断数据库写入）。

    修改 → 整组替换该条目块；删除/撤稿 → 移除其块。
    只在线上 MySQL 上发布：SQLite（单元测试 / 本地空库）直接跳过，
    避免测试进程写到线上向量库（RAG_PERSIST_DIR 是全局的）。
    """
    if not getattr(settings, "RAG_ENABLED", False):
        return "disabled"
    try:
        backend = db.get_bind().url.get_backend_name() if db is not None else None
    except Exception:
        backend = None
    if backend != "mysql":
        return f"skipped:{backend or 'unknown'}"
    try:
        from app.services.rag.indexer import (
            remove_database_knowledge_index, sync_database_knowledge_index,
        )
        if deleted:
            removed = remove_database_knowledge_index(item_or_id)
            status = "remove" if removed else "noop"
        else:
            status = sync_database_knowledge_index(item_or_id).get("action", "noop")
        try:
            from app.services.rag.retriever import _retriever_cache
            _retriever_cache.clear()
        except Exception:  # 缓存清空失败不影响索引已发布的事实
            logger.debug("清空检索缓存失败", exc_info=True)
        return status
    except ImportError:
        return "disabled:embedding-unavailable"
    except Exception as exc:
        logger.warning("知识索引同步失败(%s): %s", item_or_id, exc)
        return f"failed:{exc}"


class KnowledgeCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=50000)
    category: str = Field(..., min_length=1, max_length=50)
    crop: str = Field(default="", max_length=100)
    pest_disease: str = Field(default="", max_length=100)
    source: str = Field(default="", max_length=200)
    source_url: str = Field(default="", max_length=500)
    author: str = Field(default="", max_length=100)
    status: Literal['draft', 'published', 'archived'] = "draft"

    @field_validator("source_url")
    @classmethod
    def _check_source_url(cls, v: str) -> str:
        return validate_source_url(v)


class KnowledgeUpdate(BaseModel):
    expected_version: int = Field(..., ge=1)
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    content: Optional[str] = Field(default=None, min_length=1, max_length=50000)
    category: Optional[str] = Field(default=None, min_length=1, max_length=50)
    crop: Optional[str] = Field(default=None, max_length=100)
    pest_disease: Optional[str] = Field(default=None, max_length=100)
    source: Optional[str] = Field(default=None, max_length=200)
    source_url: Optional[str] = Field(default=None, max_length=500)
    author: Optional[str] = Field(default=None, max_length=100)
    status: Optional[Literal['draft', 'published', 'archived']] = None

    @field_validator("source_url")
    @classmethod
    def _check_source_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        return validate_source_url(v)


class KnowledgeResponse(BaseModel):
    index_status: str = 'manual_publish'
    id: str
    title: str
    content: str
    category: str
    crop: Optional[str] = ""
    pest_disease: Optional[str] = ""
    source: Optional[str] = ""
    source_url: Optional[str] = ""
    author: Optional[str] = ""
    status: str
    version: int = 1
    view_count: int = 0
    created_by: Optional[str] = None
    created_at: str
    updated_at: str


class BulkImportRequest(BaseModel):
    directory: str
    category: str = "general"
    crop: str = ""
    pest_disease: str = ""
    source: str = ""


@router.post("", response_model=KnowledgeResponse, dependencies=[Depends(require_role(["expert", "admin"]))])
def create_knowledge(
    knowledge: KnowledgeCreate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    # B7-10：发布审批策略。专家无独立发布权时，提交一律降级为草稿，必须经管理员审核。
    status = knowledge.status
    if current_user["role"] == "expert" and not settings.EXPERT_CAN_PUBLISH and status == "published":
        status = "draft"
    new_knowledge = storage.create_knowledge(
        title=knowledge.title,
        content=knowledge.content,
        category=knowledge.category,
        crop=knowledge.crop,
        pest_disease=knowledge.pest_disease,
        source=knowledge.source,
        source_url=knowledge.source_url,
        author=knowledge.author,
        status=status,
        created_by=current_user["id"]
    )
    return _to_response(new_knowledge)


@router.get("", response_model=List[KnowledgeResponse])
def list_knowledge(
    current_user: Annotated[Optional[dict], Depends(get_optional_user)],
    db: Annotated[Session, Depends(get_db)],
    category: Optional[str] = Query(None),
    crop: Optional[str] = Query(None),
    pest_disease: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None, max_length=100),
    status: Optional[str] = Query(None),
    # 游客可匿名访问，分页上限必须锁死
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100)
):
    storage = StorageService(db)
    # 游客与普通用户只能看到已发布的
    if not current_user or current_user["role"] == "user":
        status = "published"

    knowledge_list = storage.get_knowledge_list(
        category=category,
        crop=crop,
        pest_disease=pest_disease,
        keyword=keyword,
        status=status,
        skip=skip,
        limit=limit
    )
    return [_to_response(k) for k in knowledge_list]


@router.get("/categories")
def get_categories(
    current_user: Annotated[Optional[dict], Depends(get_optional_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    # 获取所有分类
    from app.models.db_models import Knowledge
    # 与面向用户的知识列表保持一致，避免草稿/损坏测试记录污染筛选项。
    published = db.query(Knowledge).filter(Knowledge.status == "published")
    categories = published.with_entities(Knowledge.category).distinct().all()
    crops = published.with_entities(Knowledge.crop).filter(Knowledge.crop != "").distinct().all()
    pests = published.with_entities(Knowledge.pest_disease).filter(Knowledge.pest_disease != "").distinct().all()

    return {
        "categories": [c[0] for c in categories if c[0]],
        "crops": [c[0] for c in crops if c[0]],
        "pest_diseases": [p[0] for p in pests if p[0]]
    }


@router.get("/{knowledge_id}", response_model=KnowledgeResponse)
def get_knowledge(
    knowledge_id: str,
    current_user: Annotated[Optional[dict], Depends(get_optional_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    knowledge = storage.get_knowledge(knowledge_id)
    if not knowledge:
        raise HTTPException(status_code=404, detail="Knowledge not found")

    # 增加浏览计数
    if (not current_user or current_user["role"] == "user") and knowledge.status != "published":
        raise HTTPException(status_code=404, detail="Knowledge not found")
    # B7-7：原子递增浏览计数，避免读改写并发丢计数。
    db.execute(
        sa_update(Knowledge)
        .where(Knowledge.id == knowledge_id)
        .values(view_count=Knowledge.view_count + 1)
    )
    db.commit()
    knowledge = storage.get_knowledge(knowledge_id)

    return _to_response(knowledge)


@router.get("/{knowledge_id}/versions")
def list_knowledge_versions(
    knowledge_id: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """历史版本仅供条目所有者和管理员管理。"""
    storage = StorageService(db)
    knowledge = storage.get_knowledge(knowledge_id)
    if not knowledge:
        raise HTTPException(status_code=404, detail="Knowledge not found")
    if current_user["role"] != "admin" and not (
        current_user["role"] == "expert" and knowledge.created_by == current_user["id"]
    ):
        raise HTTPException(status_code=403, detail="Not authorized to view knowledge versions")
    return [
        {
            "id": v.id, "knowledge_id": v.knowledge_id, "version": v.version,
            "title": v.title, "content": v.content, "category": v.category,
            "crop": v.crop, "pest_disease": v.pest_disease,
            "source": v.source, "source_url": v.source_url, "author": v.author,
            "status": v.status, "changed_by": v.changed_by,
            "created_at": to_iso(v.created_at),
        }
        for v in storage.get_knowledge_versions(knowledge_id)
    ]


@router.put("/{knowledge_id}", response_model=KnowledgeResponse, dependencies=[Depends(require_role(["expert", "admin"]))])
def update_knowledge(
    knowledge_id: str,
    update: KnowledgeUpdate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    knowledge = storage.get_knowledge(knowledge_id)
    if not knowledge:
        raise HTTPException(status_code=404, detail="Knowledge not found")

    # 检查权限
    if current_user["role"] != "admin" and knowledge.created_by != current_user["id"]:
        raise HTTPException(status_code=403, detail="Not authorized to update this knowledge")

    # B7-10：专家在审批流程下不得直接置为已发布。
    payload = update.model_dump(exclude_unset=True)
    if (payload.get("status") == "published" and current_user["role"] == "expert"
            and not settings.EXPERT_CAN_PUBLISH):
        raise HTTPException(status_code=403, detail="专家提交需管理员审核后才能发布")

    updated = storage.update_knowledge(
        knowledge_id, changed_by=current_user["id"], **payload
    )
    index_status = _sync_knowledge_index(updated, db)
    return _to_response(updated, index_status)


@router.post("/{knowledge_id}/versions/{version_id}/restore", response_model=KnowledgeResponse,
             dependencies=[Depends(require_role(["expert", "admin"]))])
def restore_knowledge_version(
    knowledge_id: str,
    version_id: str,
    expected_version: int,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """恢复历史版本；恢复前仍会自动保存当前内容，保证可再次回退。"""
    storage = StorageService(db)
    knowledge = storage.get_knowledge(knowledge_id)
    version = storage.get_knowledge_version(version_id)
    if not knowledge or not version or version.knowledge_id != knowledge_id:
        raise HTTPException(status_code=404, detail="Knowledge version not found")
    if current_user["role"] != "admin" and knowledge.created_by != current_user["id"]:
        raise HTTPException(status_code=403, detail="Not authorized to restore this knowledge")
    restored = storage.update_knowledge(
        knowledge_id, expected_version=expected_version, changed_by=current_user["id"], title=version.title,
        content=version.content, category=version.category, crop=version.crop,
        pest_disease=version.pest_disease, source=version.source,
        source_url=version.source_url, author=version.author, status=version.status,
    )
    index_status = _sync_knowledge_index(restored, db)
    return _to_response(restored, index_status)


@router.delete("/{knowledge_id}", dependencies=[Depends(require_role(["expert", "admin"]))])
def delete_knowledge(
    knowledge_id: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    knowledge = storage.get_knowledge(knowledge_id)
    if not knowledge:
        raise HTTPException(status_code=404, detail="Knowledge not found")

    if current_user["role"] != "admin" and knowledge.created_by != current_user["id"]:
        raise HTTPException(status_code=403, detail="Not authorized to delete this knowledge")

    storage.delete_knowledge(knowledge_id)
    index_status = _sync_knowledge_index(knowledge_id, db, deleted=True)
    return {"success": True, "message": "Knowledge deleted", "index_status": index_status}


@router.post("/import", dependencies=[Depends(require_role(["admin"]))])
def bulk_import(
    request: BulkImportRequest,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    """从目录批量导入知识"""
    try:
        import_directory(request.directory)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    importer = KnowledgeImporter(db)
    result = importer.import_from_directory(
        directory=request.directory,
        category=request.category,
        crop=request.crop,
        pest_disease=request.pest_disease,
        source=request.source,
        created_by=current_user["id"]
    )
    return {"success": result['failed'] == 0, "result": result}


@router.post("/import/json", dependencies=[Depends(require_role(["expert", "admin"]))])
async def import_json(
    file: UploadFile = File(...),
    current_user: Annotated[dict, Depends(get_current_active_user)] = None,
    db: Annotated[Session, Depends(get_db)] = None
):
    """导入 JSON/JSONL 格式的结构化知识"""
    content = await read_upload_capped(file, settings.MAX_KNOWLEDGE_IMPORT_SIZE, "知识文件")
    return await run_in_threadpool(_import_json_content, content, file.filename,
                                  current_user["id"], db)


def _import_json_content(content, filename, user_id, db):
    import json

    try:
        text = content.decode("utf-8-sig")
        if (filename or "").lower().endswith('.jsonl'):
            data = [json.loads(line) for line in text.splitlines() if line.strip()]
        else:
            data = json.loads(text)
            if not isinstance(data, list):
                data = [data]
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}")
    if not data:
        raise HTTPException(status_code=400, detail="知识文件不能为空")
    if len(data) > 1000:
        raise HTTPException(status_code=413, detail="单次最多导入1000条知识")
    if any(not isinstance(item, dict) or not isinstance(item.get("content"), str)
           or not item["content"].strip() for item in data):
        raise HTTPException(status_code=422, detail="每条知识必须是包含非空content文本的对象")
    # B7-2：结构化导入同样要校验来源链接协议，避免绕过创建/更新接口的白名单。
    for item in data:
        if item.get("source_url"):
            try:
                validate_source_url(item["source_url"])
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"知识来源链接协议无效: {exc}")
    importer = KnowledgeImporter(db)
    result = importer.import_structured_data(data, created_by=user_id)
    return {"success": result.get('failed', 0) == 0, "result": result}


@router.post("/rebuild-index", dependencies=[Depends(require_role(["admin"]))])
def rebuild_vector_index(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    """重建向量索引。

    索引 wiki/（整理层）与 raw/（原始资料层）两层语料，逐文件分块后写入
    向量库。目录全空时保持现有索引不变并返回提示，避免误清空正在服务
    问答的向量库。
    """
    from app.services.rag import build_index
    from app.services.rag.indexer import (
        DEFAULT_KNOWLEDGE_DIRS, DEFAULT_PERSIST_DIR, EMBED_MODEL, load_database_knowledge,
    )
    from app.services.rag.vector_store import LocalVectorStore
    from pathlib import Path

    import os
    base_docs = 0
    for kdir in DEFAULT_KNOWLEDGE_DIRS:
        if os.path.isdir(kdir):
            for ext in ("*.md", "*.txt", "*.json", "*.jsonl"):
                for _ in Path(kdir).rglob(ext):
                    base_docs += 1

    database_docs = load_database_knowledge(db)
    if base_docs == 0 and not database_docs:
        store = LocalVectorStore(DEFAULT_PERSIST_DIR, EMBED_MODEL)
        return {
            "success": True,
            "indexed_count": store.count(),
            "forced": False,
            "warning": "知识目录为空:已保持现有向量索引不变(约 "
                       f"{store.count()} 块),未执行清空重建。",
        }

    # Reload the database inside the publication lock, never pass an old router snapshot.
    try:
        count = build_index(force_rebuild=True)
    except (ValueError, TimeoutError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    from app.services.rag.retriever import _retriever_cache
    _retriever_cache.clear()
    return {"success": True, "indexed_count": count, "forced": True}


def _to_response(knowledge, index_status: str = 'manual_publish') -> KnowledgeResponse:
    return KnowledgeResponse(
        index_status=index_status,
        id=knowledge.id,
        title=knowledge.title,
        content=knowledge.content,
        category=knowledge.category,
        crop=knowledge.crop,
        pest_disease=knowledge.pest_disease,
        source=knowledge.source,
        source_url=knowledge.source_url,
        author=knowledge.author,
        status=knowledge.status,
        version=knowledge.version,
        view_count=knowledge.view_count,
        created_by=knowledge.created_by,
        created_at=to_iso(knowledge.created_at),
        updated_at=to_iso(knowledge.updated_at)
    )
