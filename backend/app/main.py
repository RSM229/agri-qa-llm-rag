from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.database import engine, TEST_CONNECTION
from app.models.db_models import Base
from app.routers import auth, sessions, chat, files
from app.config import settings
import os

Base.metadata.create_all(bind=engine)

app = FastAPI(title="AI赋农-农业病虫害智能问答系统", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

app.include_router(auth.router)
app.include_router(sessions.router)
app.include_router(chat.router)
app.include_router(files.router)


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "mysql": TEST_CONNECTION,
        "storage": "mysql" if TEST_CONNECTION else "sqlite",
        "providers": {
            "deepseek": bool(settings.DEEPSEEK_API_KEY),
            "tongyi": bool(settings.DASHSCOPE_API_KEY),
            "openai": bool(settings.OPENAI_API_KEY),
        },
    }


@app.get("/")
def root():
    return {"message": "AI赋农-农业病虫害智能问答系统 API"}
