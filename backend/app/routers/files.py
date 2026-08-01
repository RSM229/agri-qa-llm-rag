import os
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_user
from app.config import settings
from app.models.db_models import FileMeta

router = APIRouter(prefix="/api/files", tags=["files"])

os.makedirs(settings.UPLOAD_DIR, exist_ok=True)


@router.post("/upload")
def upload_file(
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
    session_id: str = "",
):
    original_name = file.filename
    file_ext = os.path.splitext(original_name)[1] if original_name else ""
    filename = f"{uuid.uuid4()}{file_ext}"
    filepath = os.path.join(settings.UPLOAD_DIR, filename)

    with open(filepath, "wb") as f:
        f.write(file.file.read())

    file_meta = FileMeta(
        id=str(uuid.uuid4()),
        user_id=current_user["id"],
        session_id=session_id,
        filename=filename,
        original_name=original_name,
        file_type=file.content_type,
        file_size=str(os.path.getsize(filepath)),
        file_path=filepath,
    )
    db.add(file_meta)
    db.commit()

    return {"success": True, "filename": filename, "url": f"/api/files/{filename}"}


@router.get("/{filename}")
def get_file(filename: str):
    filepath = os.path.join(settings.UPLOAD_DIR, filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(filepath)


@router.delete("/{filename}")
def delete_file(
    filename: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    filepath = os.path.join(settings.UPLOAD_DIR, filename)
    if os.path.exists(filepath):
        os.remove(filepath)

    file_meta = db.query(FileMeta).filter(FileMeta.filename == filename, FileMeta.user_id == current_user["id"]).first()
    if file_meta:
        db.delete(file_meta)
        db.commit()

    return {"success": True}
