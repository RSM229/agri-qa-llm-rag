"""HTTP 端到端验证：图片诊断 / 语音识别 / 语音合成三个接口（小程序实际调用路径）。

容器内运行：
    docker exec agri-rag-backend python scripts/verify_http_media.py
"""
import sys
import time

import httpx
from datetime import timedelta

sys.path.insert(0, "/app")

from app.database import SessionLocal
from app.routers.auth import create_access_token
from sqlalchemy import text

BASE = "http://127.0.0.1:8000"


def pick_user():
    db = SessionLocal()
    try:
        row = db.execute(
            text("SELECT username FROM users WHERE phone IS NOT NULL AND phone <> '' LIMIT 1")
        ).first()
        return row[0] if row else None
    finally:
        db.close()


def main():
    username = pick_user()
    if not username:
        print("数据库无可用用户")
        return
    token = create_access_token({"sub": username}, expires_delta=timedelta(minutes=10))
    headers = {"Authorization": f"Bearer {token}"}

    client = httpx.Client(timeout=httpx.Timeout(600.0), headers=headers)

    # 新建会话（三个接口都要 session_id）
    r = client.post(f"{BASE}/api/sessions", json={"title": "多模态本地自检"})
    r.raise_for_status()
    session_id = r.json()["id"]
    print("session =", session_id)

    # 1) 图片诊断
    t0 = time.time()
    with open("/app/testdata/diag_sample.jpg", "rb") as f:
        r = client.post(
            f"{BASE}/api/chat/vision/upload",
            data={"session_id": session_id, "prompt": "请识别这张图片中的病虫害", "vision_provider": "local"},
            files={"file": ("diag_sample.jpg", f, "image/jpeg")},
        )
    dt = time.time() - t0
    body = r.json()
    analysis = body.get("image_analysis", {})
    print(
        f"[图片诊断] status={r.status_code} 耗时={dt:.1f}s "
        f"provider={analysis.get('provider')} 作物={analysis.get('crop')} "
        f"病虫害={analysis.get('disease')} 置信度={analysis.get('confidence')}"
    )
    overlay = analysis.get("overlay_image") or ""
    att = analysis.get("attention") or {}
    print(
        f"  关注区域可视化: overlay_image={'有(' + str(len(overlay)) + ' 字符)' if overlay else '无'} "
        f"region_source={analysis.get('region_source')} "
        f"attention.count={att.get('count')} heatmap_peak={att.get('heatmap_peak')}"
    )
    print("  说明文本:", (body.get("content") or "")[:120].replace("\n", " "))

    # 2) 语音识别（方言样本）
    t0 = time.time()
    with open("/app/testdata/asr_sample.wav", "rb") as f:
        r = client.post(
            f"{BASE}/api/chat/audio/transcribe",
            data={"session_id": session_id, "voice_provider": "local", "dialect": "hakka"},
            files={"file": ("asr_sample.wav", f, "audio/wav")},
        )
    dt = time.time() - t0
    body = r.json()
    print(f"[语音识别] status={r.status_code} 耗时={dt:.1f}s text={body.get('text')!r}")

    # 3) 语音合成
    t0 = time.time()
    r = client.post(
        f"{BASE}/api/chat/audio/synthesize",
        json={"text": "稻飞虱可用噻嗪酮防治，注意轮换用药。", "voice_provider": "local"},
    )
    dt = time.time() - t0
    body = r.json()
    print(f"[语音合成] status={r.status_code} 耗时={dt:.1f}s success={body.get('success')} url={body.get('url')}")

    # 4) 确认健康检查中云端 provider 全部关闭
    r = client.get(f"{BASE}/api/health")
    h = r.json()
    print(f"[健康检查] local_only={h.get('local_only')} cloud={h.get('cloud_api_allowed')} providers={h.get('providers')}")

    client.close()


if __name__ == "__main__":
    main()
