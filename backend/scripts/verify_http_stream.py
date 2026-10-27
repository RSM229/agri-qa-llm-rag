"""HTTP 端到端验证：用真实 JWT 走 /api/chat/stream，确认本地模型 + RAG 来源事件正常。

容器内运行：
    docker exec agri-rag-backend python scripts/verify_http_stream.py "水稻稻飞虱怎么防治？"

Token 由容器内直接签发（不涉及任何密码），取库中第一个已完成手机号验证的用户。
"""
import json
import sys
import time

import httpx
from datetime import timedelta
from sqlalchemy import text

sys.path.insert(0, "/app")

from app.config import settings
from app.database import SessionLocal
from app.routers.auth import create_access_token, _to_user_response


def pick_user():
    db = SessionLocal()
    try:
        row = db.execute(
            text("SELECT username FROM users WHERE phone IS NOT NULL AND phone <> '' LIMIT 1")
        ).first()
        if not row:
            row = db.execute(text("SELECT username FROM users LIMIT 1")).first()
        return row[0] if row else None
    finally:
        db.close()


def main():
    question = sys.argv[1] if len(sys.argv) > 1 else "水稻稻飞虱怎么防治？"
    username = pick_user()
    if not username:
        print("数据库中没有可用用户，无法进行 HTTP 验证")
        return

    token = create_access_token({"sub": username}, expires_delta=timedelta(minutes=10))
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    with httpx.Client(timeout=httpx.Timeout(900.0)) as client:
        # 1) 新建会话
        r = client.post(
            "http://127.0.0.1:8000/api/sessions",
            headers=headers,
            json={"title": "本地模型自检"},
        )
        r.raise_for_status()
        session_id = r.json()["id"]
        print("session =", session_id, "user =", username)

        # 2) 流式问答
        payload = {
            "session_id": session_id,
            "content": question,
            "text_provider": "local",
            "model": "7b",
            "use_rag": True,
            "temperature": 0.3,
        }
        t0 = time.time()
        sources, content = [], []
        first_token_at = None
        with client.stream(
            "POST", "http://127.0.0.1:8000/api/chat/stream", headers=headers, json=payload
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line.startswith("data: "):
                    continue
                evt = json.loads(line[6:])
                if evt.get("type") == "sources":
                    sources = evt.get("sources", [])
                    print(f"[{time.time()-t0:5.1f}s] sources = {len(sources)} 条: {sources[:2]}")
                elif evt.get("type") == "message":
                    if first_token_at is None:
                        first_token_at = time.time() - t0
                    content.append(evt.get("content", ""))
                elif evt.get("type") == "done":
                    break

        answer = "".join(content)
        dt = time.time() - t0
        print(f"首字延迟 = {first_token_at:.1f}s，总耗时 = {dt:.1f}s，回答 {len(answer)} 字")
        print("---- 回答 ----")
        print(answer)
        print("--------------")
        print(
            f"结论：sources={len(sources)} 条；回答非空={bool(answer.strip())}；"
            f"含参考来源={'参考来源' in answer}"
        )


if __name__ == "__main__":
    main()
