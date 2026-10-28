"""Shared utility helpers."""
import os
from datetime import datetime, timezone
from typing import Optional, Tuple

from fastapi import HTTPException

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
