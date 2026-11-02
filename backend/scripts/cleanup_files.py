"""Retry durable physical-file cleanup: python -m scripts.cleanup_files."""
from app.database import SessionLocal
from app.services.storage_service import StorageService

if __name__ == "__main__":
    with SessionLocal() as db:
        StorageService(db).retry_file_cleanup()
