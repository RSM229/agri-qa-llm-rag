# Windows 下 sklearn/scipy 的原生扩展先加载会破坏 torch 的 c10.dll。
# torch 必须在任何 sklearn 导入前完成加载, 因此放在最先 import。
import os  # noqa: E402
import logging  # noqa: E402

try:
    import torch  # noqa: F401
except Exception:  # pragma: no cover
    pass

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.database import engine, TEST_CONNECTION, init_db
from app.models import db_models
from app.routers import (
    auth, sessions, chat, knowledge, files,
    feedback, favorites, expert, cases, admin,
)
from app.config import settings

logger = logging.getLogger(__name__)

# 创建数据库表
init_db()

app = FastAPI(title="AI赋农——面向农业病虫害的 RAG 智能问答与辅助诊断平台", version="1.0.0")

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

# 创建上传目录
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

# 注册路由
app.include_router(auth.router)
app.include_router(sessions.router)
app.include_router(chat.router)
app.include_router(knowledge.router)
app.include_router(files.router)
app.include_router(feedback.router)
app.include_router(favorites.router)
app.include_router(expert.router)
app.include_router(cases.router)
app.include_router(admin.router)


@app.get("/api/health")
def health_check():
    """健康检查。

    纯本地模式下 providers 里的云端项恒为 False；本地能力（文本/图像/语音）单独列出，
    便于区分「服务活着」与「能力可用」——此前踩过 rag_enabled 报 true 但检索实际
    静默降级的坑，这里把本地依赖的真实可用性一并暴露出来。
    """
    local_status = {}
    try:
        from app.services.ai.ollama import OllamaProvider

        provider = OllamaProvider()
        models = provider.list_models()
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
    # 这里直接探测索引文件，把"假健康"暴露出来。LocalVectorStore 构造只做文件读取，
    # 不加载 torch/sentence-transformers，对 health 路径零额外开销。
    rag_status = {
        "enabled": settings.RAG_ENABLED,
        "index_loaded": False,
        "document_count": 0,
        "embedder_available": False,
    }
    if settings.RAG_ENABLED:
        try:
            from app.services.rag.indexer import DEFAULT_PERSIST_DIR, EMBED_MODEL
            from app.services.rag.vector_store import LocalVectorStore, active_directory
            persist_dir = settings.RAG_PERSIST_DIR or DEFAULT_PERSIST_DIR
            embed_model = settings.RAG_EMBED_MODEL or EMBED_MODEL
            active = active_directory(persist_dir)
            store = LocalVectorStore(active, embed_model)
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
        "mysql": TEST_CONNECTION,
        "storage": "mysql" if TEST_CONNECTION else "sqlite",
        "local_only": settings.LOCAL_ONLY,
        "cloud_api_allowed": settings.ALLOW_CLOUD_API and not settings.LOCAL_ONLY,
        "providers": {
            "local": True,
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
