import os
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user
from app.services.storage_service import StorageService
from app.config import settings

router = APIRouter(prefix="/api/files", tags=["files"])

os.makedirs(settings.UPLOAD_DIR, exist_ok=True)


@router.post("/upload")
async def upload_file(
    file: UploadFile = File(...),
    session_id: str = Form(""),
    current_user: Annotated[dict, Depends(get_current_active_user)] = None,
    db: Annotated[Session, Depends(get_db)] = None
):
    storage = StorageService(db)

    if session_id:
        session = storage.get_session(session_id)
        if not session or session.user_id != current_user["id"]:
            raise HTTPException(status_code=404, detail="Session not found")

    # 验证文件大小
    content = await file.read()
    if len(content) > settings.MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail=f"File too large. Max size: {settings.MAX_FILE_SIZE} bytes")

    # 保存文件
    file_ext = os.path.splitext(file.filename)[1]
    new_filename = f"{uuid.uuid4()}{file_ext}"
    file_path = os.path.join(settings.UPLOAD_DIR, new_filename)

    with open(file_path, "wb") as f:
        f.write(content)

    # 记录文件元数据
    try:
        file_meta = storage.create_file_meta(
            user_id=current_user["id"],
            session_id=session_id or None,
            filename=new_filename,
            original_name=file.filename,
            file_type=file.content_type,
            file_size=str(len(content)),
            file_path=file_path
        )
    except Exception:
        # 元数据写入失败时回收已落盘文件，避免留下无法管理的孤儿文件。
        if os.path.exists(file_path):
            os.remove(file_path)
        raise

    return {
        "success": True,
        "file_id": file_meta.id,
        "filename": new_filename,
        "original_name": file.filename,
        "url": f"/api/files/{new_filename}"
    }


@router.get("/{filename}")
def get_file(filename: str):
    safe_name = os.path.basename(filename)
    if safe_name != filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    file_path = os.path.join(settings.UPLOAD_DIR, safe_name)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(file_path)


@router.delete("/{file_id}")
def delete_file(
    file_id: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    file_meta = storage.get_file_meta(file_id)
    if not file_meta or file_meta.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="File not found")

    # 删除物理文件
    if file_meta.file_path and os.path.exists(file_meta.file_path):
        os.remove(file_meta.file_path)

    storage.delete_file_meta(file_id)
    return {"success": True, "message": "File deleted"}
