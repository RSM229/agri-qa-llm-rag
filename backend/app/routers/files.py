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
from app.utils import read_upload_capped, servable_media_type, sniff_image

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

    # 分块读取并校验大小：一次性 read() 会先把整个文件读进内存，上限等于没有。
    content = await read_upload_capped(file, settings.MAX_FILE_SIZE, "图片")
    if not content:
        raise HTTPException(status_code=400, detail="文件内容为空")

    # 只接受真实图片：按文件头判定，扩展名由服务端决定。
    # 在此之前该端点不校验任何类型，上传 .html 后经 /api/files/{name} 同源返回
    # 会被浏览器当页面渲染，可读走 localStorage 里的 JWT。
    hit = sniff_image(content)
    if hit is None:
        raise HTTPException(status_code=415, detail="仅支持 JPG、PNG、WEBP 或 GIF 图片")
    file_ext, sniffed_type = hit

    # 保存文件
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
            file_type=sniffed_type,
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
    """按文件名回放图片/音频。

    这里不能加 Bearer 鉴权：`<img src>`、`<audio src>` 不会携带 Authorization 头，
    加了整站图片就全白。改为「只回放白名单类型 + 强制声明内容类型 + nosniff」：
    文件名是 UUID 不可枚举，且历史上传的非图片文件（.txt/.json 等）从此一律 404。
    """
    safe_name = os.path.basename(filename)
    if safe_name != filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    media_type = servable_media_type(os.path.splitext(safe_name)[1])
    if media_type is None:
        raise HTTPException(status_code=404, detail="File not found")

    file_path = os.path.join(settings.UPLOAD_DIR, safe_name)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(
        file_path,
        media_type=media_type,
        headers={
            # 禁止浏览器按内容猜类型（否则一个「图片」里的 HTML 可被当页面执行）
            "X-Content-Type-Options": "nosniff",
            # 万一被直接导航打开，也禁用脚本与插件
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Content-Disposition": f'inline; filename="{safe_name}"',
            "Cache-Control": "private, max-age=86400",
        },
    )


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
