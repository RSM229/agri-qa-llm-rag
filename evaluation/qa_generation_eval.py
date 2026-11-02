"""LLM 生成回答准确率评测(用于微调前后对比 + RAG 有无对比)。

当前 qa_eval.py 只评测了 RAG 检索命中率(hit@1),未评测"生成回答"质量。
本脚本直接调用任意 OpenAI 兼容接口(DeepSeek / 魔搭方舟 / 智谱 / 本地 vLLM),
对抽样问题生成回答,再判定是否覆盖参考答案的核心要点。

判定方式:
  - keyword : 从参考答案抽取关键片段做子串命中(无需额外 LLM,免费)
  - llm     : 用 judge 模型判断回答是否覆盖核心要点(更准,有 API 成本)

用法:
  python -m evaluation.qa_generation_eval --sample 30                    # 默认遵循本地/云端配置；关键词覆盖率
  python -m evaluation.qa_generation_eval --base-url <url> --api-key <k> --model <m> --judge llm
  python -m evaluation.qa_generation_eval --no-retrieve                  # 对比: 关闭 RAG
  python -m evaluation.qa_generation_eval --mock                          # 离线自测流程
"""
import argparse
import json
import os
import random
import re
import sys
import urllib.request

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.common import Timer, write_report  # noqa: E402


def load_qa_pairs(qa_path: str) -> list[dict]:
    rows = []
    with open(qa_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _default_endpoint(settings):
    if settings.LOCAL_ONLY or not settings.ALLOW_CLOUD_API:
        return settings.OLLAMA_BASE_URL.rstrip("/") + "/v1", "ollama", settings.OLLAMA_DEFAULT_MODEL
    if settings.DEEPSEEK_API_KEY:
        return settings.DEEPSEEK_API_URL, settings.DEEPSEEK_API_KEY, settings.DEEPSEEK_DEFAULT_MODEL
    if settings.ZHIPU_API_KEY:
        return settings.ZHIPU_API_URL, settings.ZHIPU_API_KEY, settings.ZHIPU_DEFAULT_MODEL
    return None, None, None


def chat_completion(base_url: str, api_key: str, model: str,
                    messages: list, max_tokens: int = 1024,
                    temperature: float = 0.3, timeout: int = 120) -> str:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


def _key_fragments(text: str, min_len: int = 8, max_frags: int = 5) -> list[str]:
    parts = re.split(r"[。；;，,\n\[\]()（）\s]", text)
    frags = [p for p in parts if len(p.strip()) >= min_len]
    return [f.strip() for f in frags[:max_frags]]


def keyword_judge(gt: str, answer: str) -> bool:
    if not answer or len(answer.strip()) < 20:
        return False
    frags = _key_fragments(gt)
    if not frags:
        return bool(gt.strip()) and gt.strip() in answer
    hits = sum(1 for f in frags if f in answer)
    return hits >= max(1, round(len(frags) * 0.5))


JUDGE_PROMPT = (
    "你是农业问答评测员。请判断【模型回答】是否覆盖了【参考答案】的核心防治要点："
    "不要求逐字一致，只要求要点正确、无严重错误。\n"
    "必须且仅回答两个字：是 或 否。\n"
    "参考答案：\n{gt}\n\n"
    "模型回答：\n{answer}"
)


def llm_judge(base_url: str, api_key: str, judge_model: str,
              gt: str, answer: str, max_tokens: int = 8) -> bool:
    prompt = JUDGE_PROMPT.format(gt=gt[:1500], answer=answer[:1500])
    resp = chat_completion(base_url, api_key, judge_model,
                           [{"role": "user", "content": prompt}],
                           max_tokens=max_tokens, temperature=0).strip()
    if resp not in ("是", "否"):
        raise ValueError("judge返回值不是有效的是/否")
    return resp == "是"


def build_request_messages(question: str, retrieve_enabled: bool, top_k: int):
    if not retrieve_enabled:
        return [{"role": "user", "content": question}]
    from app.services.rag.retriever import retrieve_with_details
    from app.services.rag.prompt import build_rag_system_prompt
    from app.config import settings
    docs = retrieve_with_details(question, top_k=top_k,
                                 initial_k=settings.RAG_INITIAL_K, rerank=settings.RAG_RERANK)
    docs = [doc for doc in docs if doc.get("score", 0) >= settings.RAG_MIN_SCORE]
    system = build_rag_system_prompt(docs)
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


def mock_answer(question: str, gt: str) -> str:
    """离线自测: 返回参考答案的截断副本,验证整套流程可跑通。"""
    return gt[: max(len(gt) - 5, 20)]


def evaluate(args) -> dict:
    settings = None
    base_url, api_key, model = args.base_url, args.api_key, args.model
    if not args.mock and not (base_url and api_key):
        from app.config import settings as s
        settings = s
        base_url, api_key, model = _default_endpoint(settings)
    if not args.mock and not (base_url and api_key):
        print("[gen] 未提供 --base-url/--api-key 且环境无可用密钥,退出")
        raise SystemExit(1)

    qa_rows = load_qa_pairs(args.qa_path)
    random.seed(42)
    rows = random.sample(qa_rows, min(args.sample, len(qa_rows)))
    print(f"[gen] 评测样本: {len(rows)} | RAG={('on' if args.retrieve else 'off')} | "
          f"judge={args.judge} | model={model or '(mock)'}")

    judge_model = args.judge_model or model
    passed, failed, errors, judge_errors = 0, 0, 0, 0
    lat_sum, lat_n = 0.0, 0
    results = []
    for row in rows:
        q = row.get("question", "")
        gt = row.get("answer", "")
        if args.mock:
            answer = mock_answer(q, gt)
        else:
            try:
                t = Timer()
                messages = build_request_messages(q, args.retrieve, args.top_k)
                answer = chat_completion(base_url, api_key, model, messages,
                                         max_tokens=args.max_tokens,
                                         temperature=args.temperature)
                lat_sum += t.elapsed()
                lat_n += 1
            except Exception as e:
                errors += 1
                results.append({"question": q, "pass": False, "error": str(e)})
                print(f"  [gen] 请求失败 '{q[:30]}': {e}")
                continue

        try:
            ok = (llm_judge(base_url, api_key, judge_model, gt, answer)
                  if args.judge == "llm" and not args.mock
                  else keyword_judge(gt, answer))
        except Exception as exc:
            judge_errors += 1
            results.append({"question": q, "pass": False, "judge_error": str(exc)})
            continue
        passed += 1 if ok else 0
        failed += 0 if ok else 1
        results.append({"question": q[:60], "pass": ok, "answer": answer[:120]})

    total = len(rows)  # 请求及判分失败不得从分母消失。
    semantic = args.judge == "llm" and not args.mock
    report = {
        "module": "qa_generation",
        "model": model or "mock",
        "retrieve_enabled": args.retrieve,
        "judge": args.judge,
        "samples": total,
        "errors": errors,
        "judge_errors": judge_errors,
        "evaluation_scope": "direct_model_not_end_to_end",
        "metric": "llm_judged_accuracy" if semantic else "keyword_coverage",
        "score": round(passed / total * 100, 2) if total else 0,
        "accuracy": (round(passed / total * 100, 2) if total else 0) if semantic else None,
        "keyword_coverage": None if semantic else (round(passed / total * 100, 2) if total else 0),
        "avg_latency_s": round(lat_sum / lat_n, 2) if lat_n else 0,
        "target": 85.0 if semantic else None,
        "pass": bool(total and passed / total >= 0.85) if semantic else None,
        "examples": results,
    }
    return report


def main():
    ap = argparse.ArgumentParser(description="LLM 生成回答准确率评测(微调前后 / RAG 有无对比)")
    ap.add_argument("--qa-path", default=os.path.join(
        os.path.dirname(__file__), "..", "datasets", "text", "qa", "qa_pairs_full.jsonl"))
    ap.add_argument("--sample", type=int, default=30)
    ap.add_argument("--base-url", default="", help="OpenAI 兼容 base url,如 https://api.deepseek.com/v1")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--model", default="", help="生成模型名(默认取环境密钥对应模型)")
    ap.add_argument("--judge", choices=["keyword", "llm"], default="keyword")
    ap.add_argument("--judge-model", default="", help="judge 模型(默认与生成模型一致)")
    ap.add_argument("--top-k", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=1024)
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--retrieve", action="store_true", default=True, help="启用 RAG(默认)")
    ap.add_argument("--no-retrieve", action="store_false", dest="retrieve", help="关闭 RAG 对比")
    ap.add_argument("--mock", action="store_true", help="离线自测流程(不使用真实 API)")
    ap.add_argument("--report-dir", default=os.path.join(os.path.dirname(__file__), "reports"))
    args = ap.parse_args()

    if not args.judge_model and args.judge == "llm":
        args.judge_model = args.model

    report = evaluate(args)
    print(f"\n=== {report['metric']} ===\n  {report['score']}% "
          f"(RAG={'on' if report['retrieve_enabled'] else 'off'}, judge={report['judge']}, "
          f"样本 {report['samples']}, 平均延迟 {report['avg_latency_s']}s)")
    print("  关键词/模拟结果仅验证覆盖率与流程，不作准确率达标结论。" if report['pass'] is None
          else f"  目标 >= 85% -> {'PASS' if report['pass'] else 'FAIL'}")

    out = write_report(report, args.report_dir, "qa_generation_report")
    print(f"[gen] 报告已写入: {out}")


if __name__ == "__main__":
    main()
