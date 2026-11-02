from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator
from typing import List, Optional, Literal
import os


class Settings(BaseSettings):
    APP_ENV: Literal["production", "development"] = "production"

    # Database
    USE_MYSQL: bool = True
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "ai_user"
    MYSQL_ALLOW_ROOT: bool = False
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
    SECRET_KEY: str = ""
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
    OLLAMA_VISION_MODEL: str = ""  # Optional installed vision-capable local model; never downloaded automatically.
    AGRI_WEATHER_ENABLED: bool = False  # Explicit per-request coordinates; no background location sharing.
    AGRI_WEB_SEARCH_KEY: str = ""  # Optional Brave Search key; never exposed to clients.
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
    CHAT_TOTAL_TIMEOUT: float = Field(300, ge=1, le=900)
    CHAT_USER_MAX_TOKENS: int = Field(2048, ge=1, le=8192)
    CHAT_ALLOWED_MODELS: str = ""  # 空值允许已配置的默认和大模型；逗号分隔可覆盖

    # 本地语音识别（FunASR）模型根目录；留空则取项目根下的 WSYue-ASR
    LOCAL_ASR_ROOT: str = ""
    LOCAL_HAKKA_MODEL_ROOT: str = ""             # 独立客家话 Whisper 模型，不能用粤语模型代替
    LOCAL_HAKKA_CT2_ROOT: str = "data/asr/hakka-int8"
    LOCAL_ASR_CPU_THREADS: int = 4
    LOCAL_HAKKA_BEAM_SIZE: int = 5
    # 启动预热本地 ASR：粤语 SenseVoice 权重 2.7GB，实测冷启动 141.9s。
    # 不预热则首个语音请求要干等两分多钟（前端必然先超时）。预热在后台线程跑，
    # 不阻塞服务就绪；LOCAL_ASR_WARMUP=0 可关闭（例如做冷启动计时实验时）。
    LOCAL_ASR_WARMUP: bool = True
    LOCAL_ASR_WARMUP_DIALECT: str = "yue"
    # 本地 ASR 输入边界与推理期限：
    # 时长上限用于拒掉过长音频（压缩字节可能远低于上传上限，但解码后体量巨大）；
    # 推理期限用于防止原生计算卡死导致请求无限挂起（原生推理无法强制中止，超时即判失败）。
    LOCAL_ASR_MAX_DURATION_SEC: float = 120.0
    LOCAL_ASR_MAX_INFERENCE_SEC: float = 120.0
    # 本地语音合成：auto = Windows 用 SAPI(pyttsx3)、Linux 用 espeak-ng
    LOCAL_TTS_ENGINE: str = "auto"
    LOCAL_TTS_VOICE: str = ""                      # 留空用引擎默认中文发音人
    LOCAL_TTS_RATE: int = 160
    # 本地 TTS 单次合成期限：espeak/SAPI 子进程已有 120s 超时；pyttsx3 走线程 +
    # 期限等待避免 runAndWait 卡死占用合成锁（B6-4）。
    LOCAL_TTS_MAX_INFERENCE_SEC: float = 120.0
    # TTS 产物保留与回收（B6-1 收尾）：
    # 合成音频是一次性播报产物，一次问答就可能落一份 wav；只登记 FileMeta 不回收
    # 会持续吃满 UPLOAD_DIR。按「超期」+「单用户超量」两条规则回收，另清扫
    # 修复前遗留的孤儿 tts_*.wav（无 FileMeta 记录）。周期任务见 main.lifespan。
    TTS_CLEANUP_ENABLED: bool = True
    TTS_RETENTION_HOURS: float = Field(24.0, ge=0.1, le=720)
    TTS_MAX_FILES_PER_USER: int = Field(50, ge=1, le=5000)
    TTS_CLEANUP_INTERVAL_SEC: float = Field(1800.0, ge=60, le=86400)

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
    RAG_CHUNK_SIZE: int = Field(480, ge=32)
    RAG_CHUNK_OVERLAP: int = Field(60, ge=0)
    RAG_SOURCE_ROOT: str = ""

    # Knowledge base
    KNOWLEDGE_BASE_DIR: str = "data/knowledge_base"

    # File upload
    UPLOAD_DIR: str = "uploads"
    MAX_FILE_SIZE: int = 10 * 1024 * 1024  # 10MB
    # 每个后端进程的推理并发；流式请求在响应结束前始终占用名额。
    INFERENCE_MAX_CONCURRENT: int = Field(2, ge=1, le=32)
    MAX_CHAT_REQUEST_SIZE: int = Field(20 * 1024 * 1024, ge=1024)
    MAX_IMAGE_PIXELS: int = Field(16_000_000, ge=1)
    IMAGE_INFERENCE_TIMEOUT: float = Field(120, ge=1, le=600)
    UPLOAD_MAX_FILES_PER_USER: int = Field(200, ge=1)
    UPLOAD_MAX_BYTES_PER_USER: int = Field(200 * 1024 * 1024, ge=1)
    UPLOAD_MAX_PER_MINUTE: int = Field(20, ge=1)
    # 知识库 JSON/JSONL 导入上限（整份文件需一次性解析，故单独放宽）
    MAX_KNOWLEDGE_IMPORT_SIZE: int = 20 * 1024 * 1024  # 20MB

    # 发布审批策略（B7-10）：专家是否拥有独立发布权。
    # False（默认）：专家提交一律为草稿，必须经管理员审核后才能发布；
    # True：专家可直接发布。请按产品权限矩阵确认后再开启。
    EXPERT_CAN_PUBLISH: bool = False

    # WeChat Mini Program
    WX_APPID: str = ""
    WX_SECRET: str = ""

    # SMS：未配置网关时默认禁用；开发验证码必须显式启用。
    AUTH_TRUSTED_PROXY_HOSTS: List[str] = []
    SMS_DEV_MODE: bool = False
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

    @model_validator(mode="after")
    def validate_credentials(self):
        if self.RAG_CHUNK_OVERLAP >= self.RAG_CHUNK_SIZE:
            raise ValueError('RAG_CHUNK_OVERLAP 必须小于 RAG_CHUNK_SIZE')
        if self.SMS_DEV_MODE and self.APP_ENV != "development":
            raise ValueError("生产环境禁止 SMS_DEV_MODE")
        if len(self.SECRET_KEY.strip()) < 32 or self.SECRET_KEY.lower() in {
            "your-secret-key-change-in-production", "your-super-secret-key-change-in-production", "change-me", "changeme",
        }:
            raise ValueError("SECRET_KEY 必须设置为至少 32 字符的独立随机密钥")
        if self.USE_MYSQL and (not self.MYSQL_PASSWORD.strip() or self.MYSQL_PASSWORD.lower() in {"root123", "password", "changeme", "your_password"}):
            raise ValueError("MYSQL_PASSWORD 必须显式配置，禁止默认弱口令")
        if self.USE_MYSQL and self.MYSQL_USER.lower() == "root" and not self.MYSQL_ALLOW_ROOT:
            raise ValueError("应用必须使用独立 MySQL 业务账号")
        return self

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
