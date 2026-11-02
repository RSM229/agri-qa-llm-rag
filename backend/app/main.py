# Windows 下 sklearn/scipy 的原生扩展先加载会破坏 torch 的 c10.dll。
# torch 必须在任何 sklearn 导入前完成加载, 因此放在最先 import。
import os  # noqa: E402
import logging  # noqa: E402
from contextlib import asynccontextmanager, suppress  # noqa: E402

try:
    import torch  # noqa: F401
except Exception:  # pragma: no cover
    pass

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from app.database import engine
from app.models import db_models
from app.routers import (
    auth, sessions, chat, knowledge, files,
    feedback, favorites, expert, cases, admin, learning,
)
from app.config import settings
from app.services.inference_guard import InferenceGuardMiddleware

logger = logging.getLogger(__name__)


def _run_tts_cleanup_once() -> dict:
    """同步执行一次 TTS 产物回收（B6-1）。周期任务在线程池里调它。"""
    from app.database import SessionLocal
    from app.services.storage_service import StorageService

    db = SessionLocal()
    try:
        return StorageService(db).cleanup_tts_files()
    finally:
        db.close()


async def _tts_cleanup_loop() -> None:
    """后台周期性回收旧 TTS 合成产物。

    合成音频是一次性播报产物（每问一次就落一份 wav），只登记不回收会吃满
    UPLOAD_DIR。这里按 TTS_RETENTION_HOURS 超期 + TTS_MAX_FILES_PER_USER 超量
    两条规则回收，并顺带清扫 B6-1 修复前遗留的无元数据孤儿文件。
    多 worker 同时跑是幂等的：删除走 file_cleanup 队列，删不掉的留给下一轮。
    """
    import asyncio

    interval = float(settings.TTS_CLEANUP_INTERVAL_SEC)
    # 错开启动高峰（此时本地 ASR 预热正在抢 CPU/磁盘），首次延后 60s 或半周期。
    await asyncio.sleep(min(60.0, interval))
    while True:
        try:
            stats = await asyncio.to_thread(_run_tts_cleanup_once)
            if any(stats.get(k) for k in ("expired", "over_quota", "orphans")):
                logger.info(
                    "TTS 产物回收：超期 %s、超量 %s、孤儿 %s、失败 %s",
                    stats.get("expired"), stats.get("over_quota"),
                    stats.get("orphans"), stats.get("failed"),
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # 清理失败不能影响服务
            logger.warning("TTS 产物回收失败：%s", exc)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """启动钩子：后台预热本地 ASR。

    粤语 SenseVoice 权重 2.7GB，容器内冷启动实测 141.9s（含一次真推理共 216.5s）。
    _load_engine 是懒加载，不预热的话这段耗时全落在用户第一次语音请求上。
    超时口径按端分开：Web（axios INFERENCE_TIMEOUT=600s）扛得住；小程序
    wx.uploadFile 默认 60s（app.json 未配 networkTimeout）扛不住，表现为
    "识别失败"——和语音功能坏掉没区别。预热走守护线程，服务立即可用，
    进度由 /api/health 的 local.asr.warmup 暴露。
    """
    try:
        if settings.LOCAL_ASR_WARMUP:
            from app.services.ai.local_asr import warmup_async

            started = warmup_async(settings.LOCAL_ASR_WARMUP_DIALECT)
            logger.info(
                "本地 ASR 后台预热已启动（dialect=%s, started=%s）",
                settings.LOCAL_ASR_WARMUP_DIALECT, started,
            )
    except Exception as exc:  # 预热失败不能拖垮服务启动
        logger.warning("本地 ASR 预热启动失败：%s", exc)

    cleanup_task = None
    _asyncio = None
    try:
        if settings.TTS_CLEANUP_ENABLED:
            import asyncio as _asyncio

            cleanup_task = _asyncio.create_task(_tts_cleanup_loop())
            logger.info(
                "TTS 产物回收已启动（保留 %.1fh，单用户上限 %s 份，周期 %.0fs）",
                settings.TTS_RETENTION_HOURS, settings.TTS_MAX_FILES_PER_USER,
                settings.TTS_CLEANUP_INTERVAL_SEC,
            )
    except Exception as exc:
        logger.warning("TTS 产物回收任务启动失败：%s", exc)

    yield

    if cleanup_task is not None:
        cleanup_task.cancel()
        # CancelledError 继承 BaseException，不能用 except Exception 兜。
        with suppress(BaseException):
            await cleanup_task


# Schema changes are run explicitly with python -m app.database.

app = FastAPI(
    title="AI赋农——面向农业病虫害的 RAG 智能问答与辅助诊断平台",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    InferenceGuardMiddleware,
    max_concurrent=settings.INFERENCE_MAX_CONCURRENT,
    max_body_bytes=settings.MAX_CHAT_REQUEST_SIZE,
    max_import_bytes=settings.MAX_KNOWLEDGE_IMPORT_SIZE + 64 * 1024,
)

# CORS 配置
# 认证走 Authorization: Bearer（无 Cookie），因此不需要 allow_credentials。
# 此前是 allow_origins=["*"] + allow_credentials=True：浏览器会回显任意 Origin，
# 等于对全网开放带凭证的跨域访问。配置成 "*" 时这里自动关掉 credentials 兜底。
_allow_all_origins = "*" in settings.CORS_ORIGINS
if _allow_all_origins:
    logger.warning(
        "CORS_ORIGINS 含通配符 '*'，已关闭 allow_credentials；生产环境请改为明确的前端来源。"
    )
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=not _allow_all_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

@app.middleware("http")
async def media_cookie(request, call_next):
    response = await call_next(request)
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer ") and response.status_code < 400:
        # Cookie grants only media access and is revalidated against revocation/account state on every read.
        response.set_cookie("media_access", authorization[7:], httponly=True,
            secure=request.url.scheme == "https", samesite="strict", path="/api/files", max_age=3600)
    return response


# 创建上传目录
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

# 注册路由
app.include_router(auth.router)
app.include_router(sessions.router)
app.include_router(chat.router)
app.include_router(knowledge.router)
app.include_router(files.router)
app.include_router(feedback.router)
app.include_router(learning.router)
app.include_router(favorites.router)
app.include_router(expert.router)
app.include_router(cases.router)
app.include_router(admin.router)


import threading
_health_lock = threading.Lock()
_health_cache = []


@app.get("/api/health")
@app.get("/api/health/live")
def liveness():
    return {"status": "ok"}


@app.get("/api/health/ready")
def readiness():
    from sqlalchemy import text
    from fastapi.responses import JSONResponse
    import httpx
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            connection.execute(text("SELECT version FROM schema_migrations WHERE version = '006_registration_invitations'" )).one()
        # The provider manager always uses local Ollama as the default, even with cloud fallback enabled.
        with httpx.Client(timeout=3.0) as client:
            response = client.get(settings.OLLAMA_BASE_URL.rstrip("/") + "/api/tags")
            response.raise_for_status()
            names = {m.get("name") for m in response.json().get("models", [])}
            if settings.OLLAMA_DEFAULT_MODEL not in names:
                raise RuntimeError("Default text model unavailable")
        if settings.RAG_ENABLED:
            # Reuse the retriever's process cache instead of reading the index for every probe.
            from app.services.rag.retriever import get_store
            store, model = get_store(settings.RAG_PERSIST_DIR, settings.RAG_EMBED_MODEL)
            if model is None or store is None or not store.count() or store._vectors is None:
                raise RuntimeError("RAG unavailable")
        return {"status": "ready"}
    except Exception:
        return JSONResponse(status_code=503, content={"status": "not_ready"})


@app.get("/api/health/details", dependencies=[Depends(auth.require_role(["admin"]))])
def health_check():
    """健康检查。

    纯本地模式下 providers 里的云端项恒为 False；本地能力（文本/图像/语音）单独列出，
    便于区分「服务活着」与「能力可用」——此前踩过 rag_enabled 报 true 但检索实际
    静默降级的坑，这里把本地依赖的真实可用性一并暴露出来。
    """
    import time
    with _health_lock:
        if _health_cache and time.monotonic() - _health_cache[0] < 30:
            return _health_cache[1]
        result = _health_details()
        _health_cache[:] = [time.monotonic(), result]
        return result


def _health_details():
    from sqlalchemy import text
    database_available = False
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        database_available = True
    except Exception:
        logger.warning("Database health probe failed")
    local_status = {}
    try:
        import httpx
        with httpx.Client(timeout=3.0) as client:
            response = client.get(settings.OLLAMA_BASE_URL.rstrip("/") + "/api/tags")
            response.raise_for_status()
            models = [item["name"] for item in response.json().get("models", [])]
        local_status = {
            "ollama_url": settings.OLLAMA_BASE_URL,
            "ollama_available": bool(models),
            "models": models,
            "default_model": settings.OLLAMA_DEFAULT_MODEL,
        }
    except Exception as exc:  # pragma: no cover - 仅用于暴露问题
        local_status = {"ollama_available": False, "error": str(exc)}

    try:
        from app.services.ai.local_tts import engine_status

        local_status["tts"] = engine_status()
    except Exception as exc:  # pragma: no cover
        local_status["tts"] = {"error": str(exc)}

    try:
        from app.services.ai.local_asr import asr_status

        local_status["asr"] = asr_status()
    except Exception as exc:  # pragma: no cover
        local_status["asr"] = {"error": str(exc)}

    # RAG 索引真实可用性校验：rag_enabled 只是配置开关，不保证索引真的加载成功
    # （例如向量库目录被空挂载覆盖时，配置仍为真，但检索会静默退化成纯大模型回答）。
    # 复用检索器缓存，索引换代时刷新；详细诊断整体缓存 30 秒。
    rag_status = {
        "enabled": settings.RAG_ENABLED,
        "index_loaded": False,
        "document_count": 0,
        "embedder_available": False,
    }
    if settings.RAG_ENABLED:
        try:
            from app.services.rag.indexer import DEFAULT_PERSIST_DIR, EMBED_MODEL
            from app.services.rag.vector_store import active_directory
            persist_dir = settings.RAG_PERSIST_DIR or DEFAULT_PERSIST_DIR
            embed_model = settings.RAG_EMBED_MODEL or EMBED_MODEL
            active = active_directory(persist_dir)
            from app.services.rag.retriever import get_store
            store, _ = get_store(persist_dir, embed_model)
            rag_status["index_dir"] = active
            rag_status["document_count"] = store.count()
            rag_status["index_loaded"] = store.count() > 0 and store._vectors is not None
            if not rag_status["index_loaded"]:
                rag_status["warning"] = "索引为空或向量未加载，检索将退化为纯大模型回答"
        except Exception as exc:  # pragma: no cover - 仅用于暴露问题
            rag_status["error"] = str(exc)

        # 只探测 embedding 后端能否 import（不加载权重，进程内零开销）。
        # 必须单独校验：索引文件完好但 sentence-transformers/datasets 缺失时，前一项
        # 依然报 index_loaded=true，而实际检索必然失败——这正是"健康但不可用"的来源。
        try:
            from app.services.rag.retriever import embedder_status

            ok, why = embedder_status()
            rag_status["embedder_available"] = ok
            if not ok:
                rag_status["embedder_error"] = why
                rag_status["warning"] = "向量化后端不可用，检索将退化为纯大模型回答"
        except Exception as exc:  # pragma: no cover - 仅用于暴露问题
            rag_status["embedder_error"] = str(exc)

        rag_status["ready"] = bool(
            rag_status["index_loaded"] and rag_status["embedder_available"]
        )

    return {
        "status": "ok",
        "mysql": database_available and engine.dialect.name == "mysql",
        "database_available": database_available,
        "storage": engine.dialect.name,
        "local_only": settings.LOCAL_ONLY,
        "cloud_api_allowed": settings.ALLOW_CLOUD_API and not settings.LOCAL_ONLY,
        "providers": {
            "local": bool(local_status.get("ollama_available")),
            "deepseek": bool(settings.DEEPSEEK_API_KEY) and settings.ALLOW_CLOUD_API and not settings.LOCAL_ONLY,
            "tongyi": bool(settings.DASHSCOPE_API_KEY) and settings.ALLOW_CLOUD_API and not settings.LOCAL_ONLY,
            "zhipu": bool(settings.ZHIPU_API_KEY) and settings.ALLOW_CLOUD_API and not settings.LOCAL_ONLY,
            "openai": bool(settings.OPENAI_API_KEY) and settings.ALLOW_CLOUD_API and not settings.LOCAL_ONLY,
        },
        "local": local_status,
        "rag_enabled": settings.RAG_ENABLED,
        "rag": rag_status,
    }


@app.get("/")
def root():
    return {"message": "AI赋农——面向农业病虫害的 RAG 智能问答与辅助诊断平台 API"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
