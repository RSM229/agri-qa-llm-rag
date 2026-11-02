"""测量小程序问答链路的 RAG、首包和总耗时。仅创建并清理临时用户/会话。"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


def elapsed(start: float) -> float:
    return round(time.perf_counter() - start, 3)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()

    from app.database import SessionLocal  # noqa: WPS433
    from app.models.db_models import ChatSession, User  # noqa: WPS433

    prefix = f"latency_{uuid.uuid4().hex[:10]}"
    password = "LatencyTest123!"
    user_id = ""
    session_id = ""
    results = {}

    with httpx.Client(base_url=args.base_url, timeout=180.0) as client:
        register = client.post("/api/auth/register", json={"username": prefix, "password": password})
        register.raise_for_status()
        register_data = register.json()
        user_id = register_data.get("id") or register_data.get("user", {}).get("id", "")
        if not user_id:
            raise RuntimeError(f"register response missing user id: {register_data}")

        login = client.post(
            "/api/auth/login",
            data={"username": prefix, "password": password},
        )
        login.raise_for_status()
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        session_start = time.perf_counter()
        session = client.post(
            "/api/sessions",
            headers=headers,
            json={"title": "问答延迟测量", "session_type": "chat"},
        )
        session.raise_for_status()
        session_id = session.json()["id"]
        results["session_create_s"] = elapsed(session_start)

        start = time.perf_counter()
        rag_search = client.post(
            "/api/chat/search",
            headers=headers,
            json={"session_id": session_id, "content": "水稻稻飞虱的防治重点是什么？"},
        )
        results["rag_search_s"] = elapsed(start)
        results["rag_search_status"] = rag_search.status_code
        results["rag_results"] = len(rag_search.json().get("results", [])) if rag_search.is_success else 0

        def measure_stream(use_rag: bool) -> dict:
            start = time.perf_counter()
            first_event = None
            first_message = None
            first_sources = None
            events = 0
            status = 0
            with client.stream(
                "POST",
                "/api/chat/stream",
                headers=headers,
                json={
                    "session_id": session_id,
                    "content": "请用一句话说明稻飞虱的防治重点。",
                    "use_rag": use_rag,
                },
            ) as response:
                status = response.status_code
                if response.status_code == 200:
                    for line in response.iter_lines():
                        if line.startswith("data: "):
                            events += 1
                            if first_event is None:
                                first_event = elapsed(start)
                            if '"type": "message"' in line and first_message is None:
                                first_message = elapsed(start)
                            if '"type": "sources"' in line and first_sources is None:
                                first_sources = elapsed(start)
            return {
                "status": status,
                "first_event_s": first_event,
                "first_sources_s": first_sources,
                "first_message_s": first_message,
                "total_s": elapsed(start),
                "events": events,
            }

        results["stream_no_rag"] = measure_stream(False)
        results["stream_with_rag"] = measure_stream(True)

    db = SessionLocal()
    try:
        if session_id:
            db.query(ChatSession).filter(ChatSession.id == session_id).delete(synchronize_session=False)
        if user_id:
            db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    print(results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
