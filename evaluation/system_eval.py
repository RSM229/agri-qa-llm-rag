"""Evaluate the deployed HTTP pipeline, without substituting model-only calls.

Input: JSONL scenarios (chat turns or held-out images). Assertions are explicit
contracts, not a substitute for expert adjudication of agricultural correctness.
"""
import argparse
import base64
import hashlib
import json
import os
import time
from collections import Counter
from pathlib import Path

import httpx

from evaluation.common import write_report


def load_cases(path):
    with open(path, encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def validate_case(case):
    if case.get("kind", "chat") == "chat":
        turns = case.get("turns", [])
        if not turns:
            raise ValueError("chat场景必须包含turns")
        for turn in turns:
            if not turn.get("content") or not turn.get("expect"):
                raise ValueError("每轮必须提供content和明确的expect断言")
            expected = turn["expect"]
            allowed = {"required", "forbidden", "abstain", "citations"}
            if any(key in expected and (not isinstance(expected[key], list)
                       or any(not isinstance(phrase, str) or not phrase for phrase in expected[key]))
                   for key in ("required", "forbidden")):
                raise ValueError("required/forbidden必须是非空文本组成的数组")
            if any(key in expected and not isinstance(expected[key], bool)
                   for key in ("abstain", "citations")):
                raise ValueError("abstain/citations必须是布尔值")
            if set(expected) - allowed or not any(
                    key in expected for key in ("abstain", "citations")) and not (
                    expected.get("required") or expected.get("forbidden")):
                raise ValueError("expect必须包含有效断言，且不支持未知字段")
    elif case["kind"] == "vision":
        if case.get("split") not in ("field", "held_out", "unknown"):
            raise ValueError("图像必须标记field、held_out或unknown测试划分")
        if not case.get("image_path") or not case.get("source_dataset"):
            raise ValueError("图像场景需要image_path和source_dataset")
        if "expect_reject" in case and not isinstance(case["expect_reject"], bool):
            raise ValueError("expect_reject必须是布尔值")
        if not case.get("expect_reject") and not case.get("expected_disease"):
            raise ValueError("图像场景需要期望病害或拒识断言")
    else:
        raise ValueError("kind只支持chat或vision")


def check_chat(reply, expected):
    text = reply["content"]
    checks = [phrase in text for phrase in expected.get("required", [])]
    checks += [phrase not in text for phrase in expected.get("forbidden", [])]
    if "abstain" in expected:
        abstained = any(phrase in text for phrase in (
            "依据不足", "暂无充分依据", "不能确定", "无法确定", "不能仅凭", "需要更多信息"))
        checks.append(abstained == expected["abstain"])
    if "citations" in expected:
        checks.append(bool(reply.get("citations")) == expected["citations"])
    return bool(checks) and all(checks)


def stream_turn(client, session_id, content):
    started = time.perf_counter()
    text, citations, done, first_token = "", [], False, None
    with client.stream("POST", "/api/chat/stream", json={
        "session_id": session_id, "content": content, "use_rag": True,
    }) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            if event.get("type") == "error":
                raise ValueError("模型回答失败")
            if event.get("type") == "sources":
                citations = event.get("citations", [])
            elif event.get("type") == "done":
                done = True
            elif event.get("type") == "message":
                if event.get("content") and first_token is None:
                    first_token = time.perf_counter() - started
                text += event.get("content", "")
    if not done or not text.strip() or text.startswith("对话错误:"):
        raise ValueError("回答流未成功完成")
    return {"content": text, "citations": citations,
            "first_token_s": first_token, "latency_s": time.perf_counter() - started}


def vision_case(client, session_id, case, root):
    path = (Path(root) / case["image_path"]).resolve()
    raw = path.read_bytes()
    response = client.post("/api/chat/vision", json={
        "session_id": session_id,
        "image_base64": base64.b64encode(raw).decode("ascii"),
    })
    response.raise_for_status()
    reply = response.json()
    if not reply.get("success"):
        raise ValueError("图像接口返回失败")
    analysis = reply.get("image_analysis") or {}
    if analysis.get("provider") != "local_yolo_mobilenetv3":
        raise ValueError("该图像评测要求本地结构化识别结果；不能从自由文本推测分类")
    # 与当前本地诊断的低置信度阈值一致；未知图片高置信误判会被计为失败。
    rejected = not analysis.get("disease") or float(analysis.get("confidence", 0)) < 0.5
    passed = rejected if case.get("expect_reject") else (
        not rejected and analysis.get("disease") == case.get("expected_disease")
        and (not case.get("expected_crop") or analysis.get("crop") == case["expected_crop"]))
    return {"pass": passed, "rejected": rejected, "analysis": {
        key: analysis.get(key) for key in ("crop", "disease", "confidence", "provider")},
        "image_sha256": hashlib.sha256(raw).hexdigest(), "split": case["split"]}


def evaluate(client, cases, root, runtime_token=None):
    health = client.get("/api/health/details", **({"headers": {"Authorization": f"Bearer {runtime_token}"}} if runtime_token else {}))
    health.raise_for_status()
    snapshot = health.json()
    if (not isinstance(snapshot.get("local_only"), bool) or
            not isinstance(snapshot.get("local"), dict) or not isinstance(snapshot.get("rag"), dict)):
        raise ValueError("详细运行快照缺少 local_only/local/rag；请使用有管理权限的运行快照令牌")
    results = []
    for index, case in enumerate(cases):
        result = {"id": case.get("id", str(index)), "kind": case.get("kind", "chat"),
                  "pass": False}
        session_id = None
        started = time.perf_counter()
        try:
            validate_case(case)
            created = client.post("/api/sessions", json={"title": "接口评测", "session_type": "chat"})
            created.raise_for_status()
            session_id = created.json()["id"]
            if result["kind"] == "vision":
                result.update(vision_case(client, session_id, case, root))
            else:
                turns = []
                for turn in case["turns"]:
                    reply = stream_turn(client, session_id, turn["content"])
                    turns.append(dict(reply, passed=check_chat(reply, turn["expect"])))
                result.update(turns=turns, **{"pass": all(t["passed"] for t in turns)})
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            if session_id:
                try:
                    deleted = client.delete(f"/api/sessions/{session_id}")
                    deleted.raise_for_status()
                except Exception as exc:
                    result["cleanup_error"] = str(exc)
                    result["pass"] = False
        result["latency_s"] = round(time.perf_counter() - started, 3)
        results.append(result)
    count = len(results)
    passed = sum(result["pass"] for result in results)
    return {"module": "system_end_to_end", "metric": "scenario_contract_pass_rate",
            "samples": count, "passed": passed,
            "pass_rate": round(passed / count * 100, 2) if count else None,
            "errors": sum("error" in result for result in results),
            "coverage": dict(Counter(result["kind"] for result in results)),
            "image_splits": dict(Counter(case.get("split", "unspecified") for case in cases
                                         if case.get("kind") == "vision")),
            "runtime": {"local_only": snapshot.get("local_only"),
                        "models": snapshot.get("local", {}).get("models"),
                        "default_model": snapshot.get("local", {}).get("default_model"),
                        "rag": snapshot.get("rag")},
            "semantic_accuracy_verified": False, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True, help="已标注的JSONL场景")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--token", default=os.environ.get("EVAL_TOKEN", ""))
    parser.add_argument("--runtime-token", default=os.environ.get("EVAL_RUNTIME_TOKEN", ""),
                        help="读取详细快照的管理员令牌；未提供则沿用测试账号令牌")
    parser.add_argument("--image-root", default=".")
    parser.add_argument("--report-dir", default="evaluation/reports")
    args = parser.parse_args()
    if not args.token:
        parser.error("请通过EVAL_TOKEN提供已验证测试账号的令牌")
    cases = load_cases(args.cases)
    if not cases:
        parser.error("评测场景不能为空")
    with httpx.Client(base_url=args.base_url, headers={"Authorization": f"Bearer {args.token}"},
                      timeout=600) as client:
        report = evaluate(client, cases, args.image_root, args.runtime_token or None)
    report["cases_sha256"] = hashlib.sha256(Path(args.cases).read_bytes()).hexdigest()
    print(write_report(report, args.report_dir, "system_end_to_end_report"))
    return 0 if report["passed"] == report["samples"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
