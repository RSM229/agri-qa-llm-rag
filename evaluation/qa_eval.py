"""QA 评测:评估 RAG 检索命中率 + (可选)真实 LLM 回答准确率。

指标:
  - hit@1 / hit@3 / hit@5    检索召回指标(基于 QA pairs 的 source 对齐)
  - answer_accuracy          可选:调用 DeepSeek 对抽样问题作答,人工/启发式判定
  - avg_retrieval_latency    检索延迟(要求 <= 3s)

用法:
  python -m evaluation.qa_eval --sample 200               # 只评测检索(离线)
  python -m evaluation.qa_eval --llm-sample 30            # 额外调用 LLM 答准确率
"""
import argparse
import os
import random
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.common import hit_rate, format_latency, Timer  # noqa: E402
from evaluation.source_match import hit_at, load_source_alias, report_alias_health  # noqa: E402

# 防止项目根目录的 datasets/ 数据目录遮蔽 HuggingFace datasets 包(命名空间包碰撞)。
# 必须在 evaluation 模块导入完成后、导致 sentence-transformers 导入前执行。
_cwd = os.path.abspath(os.getcwd())
if os.path.isdir(os.path.join(_cwd, "datasets")) and not os.path.isfile(os.path.join(_cwd, "datasets", "__init__.py")):
    sys.path = [p for p in sys.path if os.path.abspath(p or _cwd) != _cwd]


def load_qa_pairs(qa_path: str) -> list[dict]:
    import json
    rows = []
    with open(qa_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def evaluate_retrieval(qa_rows, sample: int = 200, top_k_list=(1, 3, 5), persist_dir=None):
    from app.services.rag.retriever import get_store, retrieve
    from app.services.rag.prompt import should_retrieve
    if persist_dir:
        store, _ = get_store(persist_dir)
    else:
        store, _ = get_store()
    print(f"[qa] 向量库文档数: {store.count()}")
    print(f"[qa] 评测样本: {sample} (从 {len(qa_rows)} 条 QA 中抽样)")

    # 摘要页与其 raw 原文是同源，命中任一都算答对
    wiki_sources = os.path.join(os.path.dirname(__file__), "..", "agri-wiki", "wiki", "sources")
    alias = load_source_alias(os.path.abspath(wiki_sources))
    print(f"[qa] 摘要页->原文别名: {len(alias)} 条")
    report_alias_health("[qa]")

    if sample and len(qa_rows) > sample:
        random.seed(42)
        qa_rows = random.sample(qa_rows, sample)

    hits = {k: 0 for k in top_k_list}
    total = 0
    lat_sum = 0.0
    skipped = 0
    examples = []
    for row in qa_rows:
        q = row.get("question", "")
        src = row.get("source", "")
        if not q or not should_retrieve(q):
            skipped += 1
            continue
        total += 1
        t = Timer()
        if persist_dir:
            docs = retrieve(q, top_k=max(top_k_list), persist_dir=persist_dir)
        else:
            docs = retrieve(q, top_k=max(top_k_list))
        lat_sum += t.elapsed()
        sources = [d["source"] for d in docs]
        for k in top_k_list:
            if hit_at(src, sources, k):
                hits[k] += 1
        if len(examples) < 5:
            examples.append({"question": q[:50], "expected": src[:50],
                             "top_source": sources[0][:60] if sources else ""})

    result = {
        "module": "qa",
        "samples_total": len(qa_rows),
        "samples_used": total,
        "skipped_greeting_or_short": skipped,
        "hit_rates": {f"hit@{k}": hit_rate(hits[k], total) for k in top_k_list},
        "avg_retrieval_latency_s": round(lat_sum / total, 4) if total else 0,
        "avg_retrieval_latency": format_latency(lat_sum / total) if total else "-",
        "pass_latency": (lat_sum / total <= 3.0) if total else None,
        "examples": examples,
    }
    return result


def evaluate_llm(qa_rows, sample: int = 30) -> dict:
    """关键词覆盖率不是语义准确率；所有请求失败均保留在分母中。"""
    from app.config import settings
    from evaluation.qa_generation_eval import (
        _default_endpoint, build_request_messages, chat_completion, keyword_judge)
    base_url, api_key, model = _default_endpoint(settings)
    if not base_url:
        raise ValueError("未配置可用的生成模型")
    rows = random.Random(42).sample(qa_rows, min(sample, len(qa_rows)))
    passed, errors, lat_sum = 0, 0, 0.0
    results = []
    for row in rows:
        started = Timer()
        result = {"question": row.get("question", ""), "passed": False}
        try:
            messages = build_request_messages(result["question"], True, 4)
            answer = chat_completion(base_url, api_key, model, messages)
            result.update(answer=answer, passed=keyword_judge(row.get("answer", ""), answer))
            passed += int(result["passed"])
        except Exception as exc:
            errors += 1
            result["error"] = str(exc)
        lat_sum += started.elapsed()
        results.append(result)
    total = len(rows)
    return {"module": "qa_llm", "metric": "keyword_coverage", "samples": total,
            "errors": errors, "answer_accuracy": None, "pass": None,
            "keyword_coverage": round(passed / total * 100, 2) if total else 0,
            "avg_llm_latency_s": round(lat_sum / total, 2) if total else None,
            "examples": results}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qa-path", default=os.path.join(
        os.path.dirname(__file__), "..", "datasets", "text", "qa", "qa_pairs_full.jsonl"))
    ap.add_argument("--sample", type=int, default=200)
    ap.add_argument("--llm-sample", type=int, default=0, help=">0 则评估关键词覆盖率（不作为语义准确率）")
    ap.add_argument("--report-dir", default=os.path.join(os.path.dirname(__file__), "reports"))
    args = ap.parse_args()

    qa_rows = load_qa_pairs(args.qa_path)
    print(f"[qa] 加载 QA pairs: {len(qa_rows)} 条")

    ret = evaluate_retrieval(qa_rows, args.sample)
    print("\n=== 检索命中率 ===")
    for k, v in ret["hit_rates"].items():
        print(f"  {k}: {v}%")
    print(f"  平均检索延迟: {ret['avg_retrieval_latency']}")

    llm = None
    if args.llm_sample > 0:
        llm = evaluate_llm(qa_rows, args.llm_sample)
        if llm.get("skipped_no_api"):
            print("\n  (无 API,跳过 LLM 评测)\n")
        else:
            print(f"\n=== LLM 关键词覆盖率（非准确率） ===\n  {llm['keyword_coverage']}% "
                  f"(平均延迟 {llm['avg_llm_latency_s']}s)")

    from evaluation.common import write_report
    report = {**ret, **({"llm": llm} if llm else {})}
    out = write_report(report, args.report_dir, "qa_report")
    print(f"\n[qa] 报告已写入: {out}")


if __name__ == "__main__":
    main()
