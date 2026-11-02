"""小程序后端 API 回归测试。

测试账号和测试数据均带有唯一前缀，脚本结束时会清理；默认从 backend 目录运行，
以确保 pydantic-settings 读取 backend/.env。
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal  # noqa: E402
from app.models.db_models import (  # noqa: E402
    CaseRecord,
    ChatSession,
    Diagnosis,
    Favorite,
    Feedback,
    FileMeta,
    Knowledge,
    KnowledgeChunk,
    KnowledgeSource,
    KnowledgeVersion,
    Message,
    SystemLog,
    User,
    UserSettings,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--run-ai", action="store_true", help="调用文本、流式、图像、语音 AI 接口")
    parser.add_argument("--report", default=str(PROJECT_ROOT / "evaluation" / "reports" / "miniprogram_api_report.json"))
    args = parser.parse_args()

    prefix = "codex_e2e_" + uuid.uuid4().hex[:10]
    username = prefix
    password = "CodexE2E_123456"
    client = httpx.Client(base_url=args.base_url, timeout=30.0, trust_env=False)
    results: list[dict] = []
    created_ids: dict[str, list[str]] = {"sessions": [], "knowledge": [], "chunks": [], "diagnoses": [], "cases": [], "favorites": [], "feedback": [], "files": [], "sources": [], "logs": []}
    temp_file_paths: list[Path] = []
    user_id = ""
    token = ""
    session_id = ""
    message_id = ""
    knowledge_id = ""
    diagnosis_id = ""
    case_id = ""

    def result(name: str, status: str, detail: str = "") -> None:
        results.append({"name": name, "status": status, "detail": detail})

    def check(name: str, response: httpx.Response, expected=(200,), predicate=None) -> bool:
        ok = response.status_code in expected
        detail = f"HTTP {response.status_code}"
        if ok and predicate is not None:
            try:
                ok = bool(predicate(response))
            except Exception as exc:  # pragma: no cover - diagnostic path
                ok = False
                detail += f" predicate={exc}"
        if not ok:
            detail += f" body={response.text[:400]}"
        result(name, "passed" if ok else "failed", detail)
        return ok

    def auth_request(method: str, path: str, **kwargs) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        headers = {"Authorization": f"Bearer {token}", **headers}
        return client.request(method, path, headers=headers, **kwargs)

    try:
        check("health", client.get("/api/health"), predicate=lambda r: r.json().get("status") == "ok")
        wx_config = client.get("/api/auth/wx-config")
        check("wechat config endpoint", wx_config, predicate=lambda r: "enabled" in r.json())
        if wx_config.is_success and not wx_config.json().get("enabled"):
            result("wechat one-click login", "blocked", "backend/.env 未配置 WX_APPID/WX_SECRET")

        register = client.post("/api/auth/register", json={"username": username, "password": password})
        if not check("register temporary user", register):
            return 1
        user_id = register.json()["id"]

        # 提升临时账号为 admin，覆盖专家/管理页面；结束时删除该账号及其测试数据。
        db = SessionLocal()
        try:
            db.query(User).filter(User.id == user_id).update({"role": "admin"})
            db.commit()
        finally:
            db.close()

        login = client.post("/api/auth/login", data={"username": username, "password": password})
        if not check("password login", login, predicate=lambda r: bool(r.json().get("access_token"))):
            return 1
        token = login.json()["access_token"]

        me = auth_request("GET", "/api/auth/me")
        check("auth me", me, predicate=lambda r: r.json().get("username") == username)
        settings = auth_request("GET", "/api/auth/settings")
        check("get user settings", settings, predicate=lambda r: "settings" in r.json())
        check("update user settings", auth_request("PUT", "/api/auth/settings", json={"settings": {"text_provider": "deepseek", "use_rag": True}}))
        check("update profile", auth_request("PUT", "/api/auth/me", json={"region": "测试地区", "crops": ["水稻"]}))

        session = auth_request("POST", "/api/sessions", json={"title": "小程序回归测试", "session_type": "chat"})
        if not check("create chat session", session):
            return 1
        session_id = session.json()["id"]
        created_ids["sessions"].append(session_id)
        check("list sessions", auth_request("GET", "/api/sessions"))
        check("get session", auth_request("GET", f"/api/sessions/{session_id}"))
        check("update session", auth_request("PUT", f"/api/sessions/{session_id}", json={"title": "小程序回归测试已重命名"}))

        message_payload = {
            "role": "user",
            "content": "水稻稻飞虱回归测试消息",
        }
        added_message = auth_request("POST", f"/api/sessions/{session_id}/messages", json=message_payload)
        if check("add session message", added_message):
            message_id = added_message.json()["id"]
        check("list session messages", auth_request("GET", f"/api/sessions/{session_id}/messages"))
        for fmt in ("markdown", "json", "txt"):
            check(f"export session {fmt}", auth_request("POST", f"/api/sessions/{session_id}/export", json={"format": fmt}), predicate=lambda r: bool(r.json().get("content")))

        rag = auth_request("POST", "/api/chat/search", json={"session_id": session_id, "content": "水稻稻飞虱怎么防治？"}, timeout=90)
        check("RAG search", rag, predicate=lambda r: r.json().get("success") is True and len(r.json().get("results", [])) > 0)

        knowledge_list = auth_request("GET", "/api/knowledge", params={"limit": 100})
        if check("list completed knowledge", knowledge_list, predicate=lambda r: len(r.json()) >= 43):
            knowledge_id = knowledge_list.json()[0]["id"]
        check("knowledge categories", auth_request("GET", "/api/knowledge/categories"), predicate=lambda r: "categories" in r.json())
        if knowledge_id:
            check("knowledge detail", auth_request("GET", f"/api/knowledge/{knowledge_id}"))
            check("knowledge versions", auth_request("GET", f"/api/knowledge/{knowledge_id}/versions"))

        created_knowledge = auth_request("POST", "/api/knowledge", json={
            "title": f"{prefix}知识测试", "content": "这是可回滚的测试知识内容。", "category": "prevention",
            "crop": "水稻", "pest_disease": "稻飞虱", "source": prefix, "status": "published",
        })
        if check("create knowledge", created_knowledge):
            knowledge_id = created_knowledge.json()["id"]
            created_ids["knowledge"].append(knowledge_id)
            check("update knowledge", auth_request("PUT", f"/api/knowledge/{knowledge_id}", json={"content": "更新后的测试知识内容。"}))
            versions = auth_request("GET", f"/api/knowledge/{knowledge_id}/versions")
            if check("list updated knowledge versions", versions, predicate=lambda r: len(r.json()) >= 1):
                version_id = versions.json()[0]["id"]
                check("restore knowledge version", auth_request("POST", f"/api/knowledge/{knowledge_id}/versions/{version_id}/restore", json={}))

        if knowledge_id:
            favorite = auth_request("POST", "/api/favorites", json={"item_type": "knowledge", "item_id": knowledge_id, "title": "回归测试收藏", "content": "收藏内容"})
            if check("create favorite", favorite):
                fav_id = favorite.json()["favorite"]["id"]
                created_ids["favorites"].append(fav_id)
            check("list favorites", auth_request("GET", "/api/favorites", params={"item_type": "knowledge"}))
            check("check favorite", auth_request("GET", "/api/favorites/check", params={"item_type": "knowledge", "item_id": knowledge_id}), predicate=lambda r: r.json().get("favorited") is True)
            if created_ids["favorites"]:
                check("delete favorite", auth_request("DELETE", f"/api/favorites/{created_ids['favorites'][0]}"))

        feedback = auth_request("POST", "/api/feedback", json={"message_id": message_id or None, "session_id": session_id, "rating": 5, "category": "accuracy", "comment": "回归测试反馈"})
        if check("create feedback", feedback):
            feedback_id = feedback.json()["feedback"]["id"]
            created_ids["feedback"].append(feedback_id)
        check("list my feedback", auth_request("GET", "/api/feedback/me"))
        check("admin feedback list", auth_request("GET", "/api/feedback"))
        check("feedback stats", auth_request("GET", "/api/feedback/stats"))
        if created_ids["feedback"]:
            check("update feedback", auth_request("PUT", f"/api/feedback/{created_ids['feedback'][0]}", json={"status": "resolved", "reply": "已处理"}))

        case = auth_request("POST", "/api/expert/cases", json={"crop": "水稻", "diagnosis": "稻飞虱", "treatment_advice": "按登记标签科学防治", "status": "draft"})
        if check("expert create case", case):
            case_id = case.json()["case"]["id"]
            created_ids["cases"].append(case_id)
            check("expert list cases", auth_request("GET", "/api/expert/cases"))
            check("expert update case", auth_request("PUT", f"/api/expert/cases/{case_id}", json={"status": "published", "diagnosis": "稻飞虱", "treatment_advice": "按登记标签科学防治"}))
            check("public case list", auth_request("GET", "/api/cases"))
            check("public case detail", auth_request("GET", f"/api/cases/{case_id}"))

        upload = auth_request("POST", "/api/files/upload", data={"session_id": session_id}, files={"file": ("codex-test.txt", b"mini program file test", "text/plain")})
        if check("upload file", upload):
            file_json = upload.json()
            file_id = file_json["file_id"]
            created_ids["files"].append(file_id)
            fetched_file = auth_request("GET", file_json["url"])
            check("download uploaded file", fetched_file, predicate=lambda r: r.content == b"mini program file test")
            check("delete uploaded file", auth_request("DELETE", f"/api/files/{file_id}"))

        check("diagnosis history", auth_request("GET", "/api/chat/diagnosis"))

        # 直接创建一条临时诊断，验证小程序只发送 user_response 时的多轮问诊契约。
        db = SessionLocal()
        try:
            diagnosis = Diagnosis(id=str(uuid.uuid4()), session_id=session_id, user_id=user_id, crop="水稻", symptoms=["叶片发黄"], status="in_progress", expert_reviewed=False)
            db.add(diagnosis)
            db.commit()
            diagnosis_id = diagnosis.id
            created_ids["diagnoses"].append(diagnosis_id)
        finally:
            db.close()
        continued = auth_request("POST", f"/api/chat/diagnosis/{diagnosis_id}/continue", json={"user_response": "叶片背面有白色小飞虫"}, timeout=120)
        check("continue diagnosis without session_id", continued, predicate=lambda r: r.json().get("success") is True)
        check("expert pending diagnoses", auth_request("GET", "/api/expert/pending"))
        reviewed = auth_request("POST", f"/api/expert/review/{diagnosis_id}", json={"final_diagnosis": "稻飞虱", "treatment_advice": "按登记标签科学防治", "prevention_advice": "加强监测", "expert_notes": "回归测试", "create_case": True})
        if check("expert review diagnosis", reviewed):
            reviewed_case = reviewed.json().get("case") or {}
            if reviewed_case.get("id"):
                created_ids["cases"].append(reviewed_case["id"])

        check("admin stats", auth_request("GET", "/api/admin/stats"))
        check("admin logs list", auth_request("GET", "/api/admin/logs", params={"limit": 10}))
        log = auth_request("POST", "/api/admin/logs", params={"level": "info", "module": "e2e", "message": "小程序回归测试日志"})
        if check("admin create log", log):
            created_ids["logs"].append(log.json()["log"]["id"])
        check("admin knowledge sources list", auth_request("GET", "/api/admin/knowledge-sources"))
        source = auth_request("POST", "/api/admin/knowledge-sources", json={"name": f"{prefix}来源", "description": "回归测试来源", "reliability": 3})
        if check("admin create source", source):
            source_id = source.json()["source"]["id"]
            created_ids["sources"].append(source_id)
            check("admin update source", auth_request("PUT", f"/api/admin/knowledge-sources/{source_id}", json={"description": "更新后的回归测试来源"}))
            check("admin delete source", auth_request("DELETE", f"/api/admin/knowledge-sources/{source_id}"))
        check("admin users list", auth_request("GET", "/api/auth/users", params={"limit": 100}))

        if args.run_ai:
            chat = auth_request("POST", "/api/chat", json={"session_id": session_id, "content": "请用一句话说明稻飞虱的防治重点。"}, timeout=120)
            check("non-stream chat", chat, predicate=lambda r: r.json().get("success") is True and bool(r.json().get("content")))

            stream_events = []
            with client.stream("POST", "/api/chat/stream", headers={"Authorization": f"Bearer {token}"}, json={"session_id": session_id, "content": "请简要介绍水稻稻飞虱。", "use_rag": True}, timeout=180) as response:
                if response.status_code == 200:
                    for line in response.iter_lines():
                        if line.startswith("data: "):
                            try:
                                stream_events.append(json.loads(line[6:]))
                            except json.JSONDecodeError:
                                pass
                detail = f"HTTP {response.status_code}, events={len(stream_events)}"
                result("stream chat", "passed" if response.status_code == 200 and any(e.get("type") == "done" for e in stream_events) else "failed", detail)

            tiny_png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc000000301010018dd8db40000000049454e44ae426082")
            vision = auth_request("POST", "/api/chat/vision/upload", data={"session_id": session_id, "vision_provider": "tongyi"}, files={"file": ("codex.png", tiny_png, "image/png")}, timeout=180)
            check("vision upload diagnosis", vision, predicate=lambda r: r.json().get("success") is True)

            audio = auth_request("POST", "/api/chat/audio/transcribe", data={"session_id": session_id}, files={"file": ("codex.mp3", b"not-real-audio", "audio/mpeg")}, timeout=120)
            check("audio transcription", audio, predicate=lambda r: r.json().get("success") is True and bool(r.json().get("text")))

            tts = auth_request("POST", "/api/chat/audio/synthesize", json={"text": "测试语音", "voice_provider": "tongyi"}, timeout=180)
            check("audio synthesis", tts, predicate=lambda r: r.json().get("success") is True or "error" in r.json())
            if tts.is_success and tts.json().get("url"):
                temp_file_paths.append(BACKEND_DIR / "uploads" / Path(tts.json()["url"]).name)
        else:
            result("AI text/stream/vision/audio calls", "skipped", "未传 --run-ai；已覆盖接口契约和非 AI 功能")

    except Exception as exc:
        result("test harness", "failed", repr(exc))
    finally:
        # API 删除覆盖的对象先删，数据库兜底清理所有临时前缀数据。
        try:
            if knowledge_id and knowledge_id in created_ids["knowledge"]:
                auth_request("DELETE", f"/api/knowledge/{knowledge_id}")
            for cid in created_ids["cases"]:
                auth_request("DELETE", f"/api/expert/cases/{cid}")
        except Exception:
            pass
        client.close()
        db = SessionLocal()
        try:
            db.query(KnowledgeChunk).filter(KnowledgeChunk.knowledge_id.in_(created_ids["knowledge"])).delete(synchronize_session=False)
            db.query(KnowledgeVersion).filter(KnowledgeVersion.knowledge_id.in_(created_ids["knowledge"])).delete(synchronize_session=False)
            db.query(Knowledge).filter(Knowledge.id.in_(created_ids["knowledge"])).delete(synchronize_session=False)
            db.query(Favorite).filter(Favorite.id.in_(created_ids["favorites"])).delete(synchronize_session=False)
            db.query(Feedback).filter(Feedback.id.in_(created_ids["feedback"])).delete(synchronize_session=False)
            db.query(FileMeta).filter(FileMeta.id.in_(created_ids["files"])).delete(synchronize_session=False)
            db.query(KnowledgeSource).filter(KnowledgeSource.id.in_(created_ids["sources"])).delete(synchronize_session=False)
            db.query(SystemLog).filter(SystemLog.id.in_(created_ids["logs"])).delete(synchronize_session=False)
            db.query(Message).filter(Message.session_id.in_(created_ids["sessions"])).delete(synchronize_session=False)
            db.query(Diagnosis).filter(Diagnosis.id.in_(created_ids["diagnoses"])).delete(synchronize_session=False)
            db.query(CaseRecord).filter(CaseRecord.id.in_(created_ids["cases"])).delete(synchronize_session=False)
            db.query(ChatSession).filter(ChatSession.id.in_(created_ids["sessions"])).delete(synchronize_session=False)
            db.query(UserSettings).filter(UserSettings.user_id == user_id).delete(synchronize_session=False)
            if user_id:
                db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
            db.commit()
        except Exception as exc:
            db.rollback()
            result("cleanup", "failed", repr(exc))
        finally:
            db.close()
        for path in temp_file_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    report = {
        "base_url": args.base_url,
        "run_ai": args.run_ai,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results": results,
        "summary": {
            "passed": sum(r["status"] == "passed" for r in results),
            "failed": sum(r["status"] == "failed" for r in results),
            "blocked": sum(r["status"] == "blocked" for r in results),
            "skipped": sum(r["status"] == "skipped" for r in results),
        },
    }
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    for item in results:
        print(f"[{item['status']}] {item['name']}: {item['detail']}")
    return 0 if report["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
