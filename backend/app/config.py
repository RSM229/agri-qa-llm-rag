from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional
import os


class Settings(BaseSettings):
    # Database
    USE_MYSQL: bool = True
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_DATABASE: str = "ai_assistant"
    # 启动时等待 MySQL 就绪的重试次数与间隔。
    # 背景：MySQL 官方镜像初始化阶段会先起一个 --skip-networking 的临时实例，
    # 此时 docker healthcheck（mysqladmin ping -h localhost，走 socket）已经通过，
    # 但 TCP 3306 还没监听 —— 后端此刻连接会失败。必须自己重试，否则会误判为
    # "数据库不可用" 并回退到 SQLite。
    MYSQL_CONNECT_RETRIES: int = 15
    MYSQL_CONNECT_RETRY_DELAY: float = 2.0

    # Auth
    SECRET_KEY: str = "your-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # ================= 纯本地推理（默认）=================
    # LOCAL_ONLY=True 时：文本走本机 Ollama，图像走本地 YOLO+MobileNetV3，
    # 语音识别走本地 FunASR，语音合成走本地 espeak-ng/SAPI。
    # 所有云端 provider（DeepSeek/通义/智谱/OpenAI）只在 LOCAL_ONLY=False 且
    # 配置了对应 key 时才会注册，默认不会发起任何外部请求。
    LOCAL_ONLY: bool = True
    ALLOW_CLOUD_API: bool = False

    # 本地大模型服务（Ollama）。容器内需用 host.docker.internal 指向宿主机。
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_DEFAULT_MODEL: str = "qwen2.5:latest"   # 7B，约 7.8 tok/s（纯 CPU）
    OLLAMA_LARGE_MODEL: str = "qwen2.5:14b"        # 14B，约 3.9 tok/s（纯 CPU）
    OLLAMA_KEEP_ALIVE: str = "30m"                 # 常驻显存/内存，避免每次冷加载
    OLLAMA_NUM_CTX: int = 4096                     # 本地 CPU 下 prompt 处理与 ctx 成正比，4096 够用且省一半
    OLLAMA_MAX_TOKENS: int = 700                   # 输出上限，控制 CPU 下的响应时间（7B ≈ 90s）
    OLLAMA_CONNECT_TIMEOUT: float = 10.0
    OLLAMA_READ_TIMEOUT: float = 600.0
    # 本地模式下单篇检索资料的截断长度（CPU 推理的 prompt 处理时间与此强相关）
    LOCAL_CONTEXT_CHARS: int = 300
    # 对话历史条数上限。CPU 推理下把 100 条历史塞 prompt 会让首字延迟飙到 30s+，
    # 取 8（最近 4 轮问答）即可兼顾多轮上下文与响应速度。
    CHAT_HISTORY_LIMIT: int = 8

    # 本地语音识别（FunASR）模型根目录；留空则取项目根下的 WSYue-ASR
    LOCAL_ASR_ROOT: str = ""
    LOCAL_HAKKA_MODEL_ROOT: str = ""             # 独立客家话 Whisper 模型，不能用粤语模型代替
    LOCAL_HAKKA_CT2_ROOT: str = "data/asr/hakka-int8"
    LOCAL_ASR_CPU_THREADS: int = 4
    LOCAL_HAKKA_BEAM_SIZE: int = 5
    # 本地语音合成：auto = Windows 用 SAPI(pyttsx3)、Linux 用 espeak-ng
    LOCAL_TTS_ENGINE: str = "auto"
    LOCAL_TTS_VOICE: str = ""                      # 留空用引擎默认中文发音人
    LOCAL_TTS_RATE: int = 160

    # ================= 云端 API（默认全部关闭）=================
    # AI Providers
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_API_URL: str = "https://api.deepseek.com/v1/chat/completions"
    DEEPSEEK_DEFAULT_MODEL: str = "deepseek-chat"

    ZHIPU_API_KEY: str = ""
    ZHIPU_API_URL: str = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    ZHIPU_DEFAULT_MODEL: str = "glm-4-flash"

    DASHSCOPE_API_KEY: str = ""
    TONGYI_CHAT_MODEL: str = "qwen-max"
    TONGYI_VISION_MODEL: str = "qwen-vl-max"
    TONGYI_ASR_MODEL: str = "paraformer-realtime-v2"
    TONGYI_TTS_MODEL: str = "sambert-zhichu-v1"

    OPENAI_API_KEY: str = ""
    OPENAI_API_URL: str = "https://api.openai.com/v1"

    # RAG
    RAG_ENABLED: bool = True
    # 本地 CPU 模式取 3 篇即可（每篇截断 300 字），兼顾上下文质量与 prompt 处理速度
    RAG_TOP_K: int = 3
    # 两阶段检索的重排候选数。CrossEncoder 在 CPU 上约 0.22s/条，
    # k=5 -> ~1.1s，比原 k=8 省 0.7s 且 top3 召回基本不丢
    RAG_INITIAL_K: int = 5
    # 是否启用 CrossEncoder 重排。
    # 2026-10-26 起默认关闭：117 条自然提问集消融显示重排增益不显著
    # （hit@1 +0.86，McNemar p=1.0；top3 用户口径 answer@3 纯向量反超 97.44 vs 95.73），
    # 代价是检索延迟 271ms -> 4494ms（16 倍）。chunk 级诊断（800 观测）进一步表明
    # 重排器存在「页面类型偏好」（公文/方案页 +0.702 vs 词条页 +0.539），
    # 与页面/chunk 长度基本无关，长度惩罚类改造无效。
    # 代码与开关完整保留，设 RAG_RERANK=true 可随时回退复现两阶段检索。
    # 依据: outputs/natural-qa-评测报告-20261023.md 第三、四、六节。
    RAG_RERANK: bool = False
    RAG_PERSIST_DIR: str = "data/vector_store"
    RAG_COLLECTION: str = "agri_knowledge"
    RAG_EMBED_MODEL: str = "BAAI/bge-base-zh-v1.5"
    RAG_RERANK_MODEL: str = "BAAI/bge-reranker-base"
    RAG_MIN_SCORE: float = 0.2
    RAG_CHUNK_SIZE: int = 480
    RAG_CHUNK_OVERLAP: int = 60

    # Knowledge base
    KNOWLEDGE_BASE_DIR: str = "data/knowledge_base"

    # File upload
    UPLOAD_DIR: str = "uploads"
    MAX_FILE_SIZE: int = 10 * 1024 * 1024  # 10MB
    # 知识库 JSON/JSONL 导入上限（整份文件需一次性解析，故单独放宽）
    MAX_KNOWLEDGE_IMPORT_SIZE: int = 20 * 1024 * 1024  # 20MB

    # WeChat Mini Program
    WX_APPID: str = ""
    WX_SECRET: str = ""

    # SMS (留空则为开发模式：验证码打印到日志)
    SMS_API_URL: str = ""
    SMS_API_KEY: str = ""
    SMS_SIGN_NAME: str = ""

    # CORS：默认只放行本地开发前端。**不要用 "*"**，否则任何站点都能跨域调接口；
    # 通配符时 main.py 会自动关闭 allow_credentials 兜底。
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Multi-turn diagnosis: one initial submission plus one follow-up round.
    DIAGNOSIS_MAX_ROUNDS: int = 2

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
