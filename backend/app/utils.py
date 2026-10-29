"""Shared utility helpers."""
import os
import base64
import binascii
import io
from datetime import datetime, timezone
from typing import Optional, Tuple

from fastapi import HTTPException


def validate_image_base64(value: str) -> str:
    """Reject oversized/invalid images before inference or database persistence."""
    from app.config import settings
    from PIL import Image

    encoded = value.split(",", 1)[1] if value.startswith("data:") and "," in value else value
    if len(encoded) > 4 * ((settings.MAX_FILE_SIZE + 2) // 3):
        raise ValueError("图片超过大小上限")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("图片base64编码无效") from exc
    if not raw or len(raw) > settings.MAX_FILE_SIZE:
        raise ValueError("图片为空或超过大小上限")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ("JPEG", "PNG", "WEBP", "GIF"):
                raise ValueError("不支持的图片格式")
            if image.width * image.height > settings.MAX_IMAGE_PIXELS:
                raise ValueError("图片像素过多，请缩小图片")
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
    except Exception as exc:
        raise ValueError("图片无效或像素超过上限，请重新上传") from exc
    return value


def owned_image_base64(value: str, db, user_id: str, session_id: str) -> str:
    """Resolve only owned local uploads, never fetch a client-supplied URL."""
    if not value.startswith("/api/files/"):
        return validate_image_base64(value)
    from pathlib import Path
    from app.config import settings
    from app.models.db_models import FileMeta

    filename = value.removeprefix("/api/files/")
    root = Path(settings.UPLOAD_DIR).resolve()
    path = (root / filename).resolve()
    metadata = db.query(FileMeta).filter(FileMeta.filename == filename,
                                        FileMeta.user_id == user_id).first()
    if (not metadata or metadata.session_id not in (None, session_id)
            or not path.is_relative_to(root) or not path.is_file()):
        raise HTTPException(status_code=404, detail="图片不存在或不属于当前会话")
    with path.open("rb") as source:
        content = source.read(settings.MAX_FILE_SIZE + 1)
    if len(content) > settings.MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="图片超过大小上限")
    encoded = base64.b64encode(content).decode("ascii")
    try:
        return validate_image_base64(encoded)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="图片无法解析") from exc

# 分块读取上传内容，避免一次性 read() 把整个文件塞进内存。
UPLOAD_CHUNK_SIZE = 256 * 1024

# 落盘与回放的扩展名白名单。上传时**由服务端按文件头决定**扩展名，不采信客户端声明，
# 否则上传 .html/.svg 再经 /api/files/{name} 同源返回就是一枚存储型 XSS。
IMAGE_MAGIC: Tuple[Tuple[bytes, str, str], ...] = (
    (b"\xff\xd8\xff", ".jpg", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", ".png", "image/png"),
    (b"GIF87a", ".gif", "image/gif"),
    (b"GIF89a", ".gif", "image/gif"),
)

# 回放时使用的 media_type：只放行图片与音频（TTS 返回 /api/files/tts_*.wav 供 <audio> 播放）。
SERVABLE_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}


def sniff_image(data: bytes) -> Optional[Tuple[str, str]]:
    """按文件头判断是否受支持图片，返回 (扩展名, MIME)；不是图片则返回 None。

    只看魔数不看声明类型，所以把 HTML 改名为 .png 也会被拒。
    """
    if not data:
        return None
    for magic, ext, mime in IMAGE_MAGIC:
        if data.startswith(magic):
            return ext, mime
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


def servable_media_type(ext: str) -> Optional[str]:
    """回放白名单查询：未知扩展名（.html/.svg/.txt…）一律返回 None，由调用方转 404。"""
    return SERVABLE_MEDIA_TYPES.get((ext or "").lower())


# 来源/外链协议白名单：只允许 http/https，杜绝 javascript:/data:/file: 等危险协议
# 经 <a href> 点击或新窗口打开时执行脚本（B7-2）。
ALLOWED_URL_SCHEMES = frozenset({"http", "https"})


def validate_source_url(value: str | None) -> str:
    """校验知识/来源链接协议；空字符串放行，其余必须是显式 http/https。

    没有协议的裸域名（如 ``example.com``）会被拒绝，避免被当作相对路径或危险协议。
    """
    from urllib.parse import urlparse

    if not value:
        return ""
    parsed = urlparse(value)
    if not parsed.scheme:
        raise ValueError("来源链接必须包含 http:// 或 https:// 协议")
    if parsed.scheme.lower() not in ALLOWED_URL_SCHEMES:
        raise ValueError(f"不支持的来源链接协议: {parsed.scheme}")
    return value


async def read_upload_capped(file, max_bytes: int, label: str = "文件") -> bytes:
    """分块读取上传内容，累计超过 max_bytes 立即抛 413。

    与「先 await file.read() 再判 len()」的区别：后者会先把整个文件读进内存，
    上限形同虚设（超大文件可直接把进程撑爆）。
    """
    chunks = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"{label}过大，上限 {max_bytes // (1024 * 1024)}MB",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def sniff_audio_suffix(data: bytes) -> str:
    """按文件头推断音频扩展名，仅用于解析临时文件命名。"""
    if data[:4] == b"RIFF":
        return ".wav"
    if data[:3] == b"ID3":
        return ".mp3"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return ".m4a"
    if data[:4] == b"OggS":
        return ".ogg"
    return ".wav"


def to_iso(dt: datetime | None) -> str | None:
    """Serialize a naive datetime (assumed UTC) to ISO-8601 with +00:00 suffix.

    SQLite's ``current_timestamp()`` stores UTC time as a naive datetime.
    Without an explicit timezone suffix, JavaScript's ``new Date()`` misinterprets
    it as local time, causing an 8-hour offset for UTC+8 users.  This helper
    appends ``+00:00`` so browsers correctly convert UTC → local time.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()
