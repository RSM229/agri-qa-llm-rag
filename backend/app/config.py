from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    USE_MYSQL: bool = True
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_DATABASE: str = "ai_assistant"

    SECRET_KEY: str = "your-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_API_URL: str = "https://api.deepseek.com/v1/chat/completions"
    DEEPSEEK_DEFAULT_MODEL: str = "deepseek-chat"

    DASHSCOPE_API_KEY: str = ""
    TONGYI_VISION_MODEL: str = "qwen-vl-max"
    TONGYI_ASR_MODEL: str = "paraformer-realtime-v2"
    TONGYI_TTS_MODEL: str = "sambert-zhichu-v1"

    OPENAI_API_KEY: str = ""
    OPENAI_API_URL: str = "https://api.openai.com/v1"

    UPLOAD_DIR: str = "uploads"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
