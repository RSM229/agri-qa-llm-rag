"""系统稳定性测试:验证 API 可用性、并发处理能力和响应时间。

用法:
  python -m evaluation.stability_test [--base-url http://127.0.0.1:8080] [--concurrent 10] [--rounds 50]

目标:
  - 系统稳定性 >= 95% (请求成功率)
  - 平均响应时间 <= 3s
"""
import argparse
import json
import os
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.common import write_report, format_latency


def api_get(base_url: str, path: str, token: str = "") -> dict:
    url = f"{base_url}{path}"
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, headers=headers)
    try:
        with urlopen(req, timeout=10) as resp:
            return {"status": resp.status, "ok": True, "time": 0}
    except (URLError, HTTPError) as e:
        return {"status": getattr(e, "code", 0), "ok": False, "error": str(e)}
    except Exception as e:
        return {"status": 0, "ok": False, "error": str(e)}


def api_post(base_url: str, path: str, data: dict, token: str = "") -> dict:
    url = f"{base_url}{path}"
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(data).encode("utf-8")
    req = Request(url, data=body, headers=headers, method="POST")
    try:
        with urlopen(req, timeout=30) as resp:
            return {"status": resp.status, "ok": True}
    except (URLError, HTTPError) as e:
        return {"status": getattr(e, "code", 0), "ok": False, "error": str(e)}
    except Exception as e:
        return {"status": 0, "ok": False, "error": str(e)}


def test_health(base_url: str) -> dict:
    t0 = time.perf_counter()
    result = api_get(base_url, "/api/health")
    latency = time.perf_counter() - t0
    return {
        "test": "health",
        "success": result["ok"],
        "latency_ms": round(latency * 1000, 1),
    }


def test_login(base_url: str) -> dict:
    t0 = time.perf_counter()
    result = api_post(base_url, "/api/auth/login", {
        "username": "stability_test_user",
        "password": "test123456",
    })
    latency = time.perf_counter() - t0
    return {
        "test": "login",
        "success": result["ok"] or result["status"] == 401,
        "latency_ms": round(latency * 1000, 1),
    }


def test_sessions_list(base_url: str, token: str) -> dict:
    t0 = time.perf_counter()
    result = api_get(base_url, "/api/sessions", token)
    latency = time.perf_counter() - t0
    return {
        "test": "sessions_list",
        "success": result["ok"],
        "latency_ms": round(latency * 1000, 1),
    }


def test_chat_stream(base_url: str, token: str, session_id: str) -> dict:
    t0 = time.perf_counter()
    result = api_post(base_url, "/api/chat/stream", {
        "session_id": session_id,
        "content": "你好，请简单介绍一下自己",
    }, token)
    latency = time.perf_counter() - t0
    return {
        "test": "chat_stream",
        "success": result["ok"],
        "latency_ms": round(latency * 1000, 1),
    }


def run_single_round(base_url: str, token: str, session_id: str) -> list:
    results = []
    results.append(test_health(base_url))
    results.append(test_sessions_list(base_url, token))
    if session_id:
        results.append(test_chat_stream(base_url, token, session_id))
    return results


def main():
    ap = argparse.ArgumentParser(description="系统稳定性测试")
    ap.add_argument("--base-url", default="http://127.0.0.1:8080")
    ap.add_argument("--concurrent", type=int, default=5, help="并发数")
    ap.add_argument("--rounds", type=int, default=20, help="测试轮数")
    ap.add_argument("--report-dir", default=os.path.join(os.path.dirname(__file__), "reports"))
    args = ap.parse_args()

    print(f"[stability] 目标: {args.base_url}")
    print(f"[stability] 并发: {args.concurrent}, 轮数: {args.rounds}")

    health = test_health(args.base_url)
    if not health["success"]:
        print("[stability] 后端服务不可用，请先启动后端")
        return 1

    token = ""
    session_id = ""
    try:
        reg_result = api_post(args.base_url, "/api/auth/register", {
            "username": f"stability_test_{int(time.time())}",
            "password": "test123456",
        })
        login_data = {
            "username": f"stability_test_{int(time.time())}",
            "password": "test123456",
        }
    except Exception:
        pass

    login_result = api_post(args.base_url, "/api/auth/login", {
        "username": "test",
        "password": "test",
    })

    all_results = []
    total_requests = 0
    successful_requests = 0
    total_latency = 0.0
    start_time = time.perf_counter()

    print(f"\n[stability] 开始稳定性测试...")

    for round_num in range(args.rounds):
        round_results = []
        with ThreadPoolExecutor(max_workers=args.concurrent) as executor:
            futures = []
            for _ in range(args.concurrent):
                futures.append(executor.submit(run_single_round, args.base_url, token, session_id))

            for future in as_completed(futures):
                try:
                    results = future.result()
                    round_results.extend(results)
                except Exception as e:
                    round_results.append({
                        "test": "unknown",
                        "success": False,
                        "latency_ms": 0,
                        "error": str(e),
                    })

        for r in round_results:
            total_requests += 1
            if r["success"]:
                successful_requests += 1
            total_latency += r.get("latency_ms", 0)
            all_results.append(r)

        if (round_num + 1) % 10 == 0:
            current_rate = successful_requests / total_requests * 100
            print(f"  进度: {round_num+1}/{args.rounds}  成功率: {current_rate:.1f}%")

    elapsed = time.perf_counter() - start_time
    success_rate = successful_requests / total_requests * 100 if total_requests else 0
    avg_latency = total_latency / total_requests if total_requests else 0

    per_test = {}
    for r in all_results:
        t = r["test"]
        if t not in per_test:
            per_test[t] = {"total": 0, "success": 0, "latency_sum": 0}
        per_test[t]["total"] += 1
        if r["success"]:
            per_test[t]["success"] += 1
        per_test[t]["latency_sum"] += r.get("latency_ms", 0)

    per_test_report = {}
    for t, stats in per_test.items():
        per_test_report[t] = {
            "total": stats["total"],
            "success": stats["success"],
            "success_rate": round(stats["success"] / stats["total"] * 100, 1) if stats["total"] else 0,
            "avg_latency_ms": round(stats["latency_sum"] / stats["total"], 1) if stats["total"] else 0,
        }

    report = {
        "module": "stability",
        "base_url": args.base_url,
        "concurrent": args.concurrent,
        "rounds": args.rounds,
        "elapsed_s": round(elapsed, 2),
        "total_requests": total_requests,
        "successful_requests": successful_requests,
        "success_rate": round(success_rate, 2),
        "pass_target_95": success_rate >= 95.0,
        "avg_latency_ms": round(avg_latency, 1),
        "avg_latency": format_latency(avg_latency / 1000),
        "pass_target_latency": avg_latency <= 3000,
        "per_test": per_test_report,
    }

    out = write_report(report, args.report_dir, "stability_report")

    print(f"\n=== 稳定性测试结果 ===")
    print(f"  总请求数: {total_requests}")
    print(f"  成功请求: {successful_requests}")
    print(f"  成功率: {success_rate:.2f}% (目标 >= 95%) -> {'PASS' if success_rate >= 95 else 'FAIL'}")
    print(f"  平均延迟: {format_latency(avg_latency / 1000)} (目标 <= 3s) -> {'PASS' if avg_latency <= 3000 else 'FAIL'}")
    print(f"  测试耗时: {elapsed:.1f}s")
    print(f"\n  各接口详情:")
    for t, stats in per_test_report.items():
        print(f"    {t}: {stats['success_rate']}% ({stats['total']}次, avg={stats['avg_latency_ms']}ms)")
    print(f"\n  报告: {out}")
    return 0 if success_rate >= 95 else 1


if __name__ == "__main__":
    sys.exit(main())
