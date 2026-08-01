from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from app.config import settings

try:
    SQLALCHEMY_DATABASE_URL = f"mysql+mysqlconnector://{settings.MYSQL_USER}:{settings.MYSQL_PASSWORD}@{settings.MYSQL_HOST}:{settings.MYSQL_PORT}/{settings.MYSQL_DATABASE}"
    engine = create_engine(SQLALCHEMY_DATABASE_URL)
    TEST_CONNECTION = True
    try:
        with engine.connect():
            pass
    except Exception:
        TEST_CONNECTION = False
except Exception:
    TEST_CONNECTION = False

if not TEST_CONNECTION:
    SQLALCHEMY_DATABASE_URL = "sqlite:///./ai_assistant.db"
    engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
