"""离线检索质量评测(无需 API): 在干净向量库上复测 普通RAG(B) / 本系统(C) 的 hit@1 / hit@5。

三方对比实验 comparison_eval.py 的"知识检索相关性"部分依赖 DeepSeek 生成+判定,
当 API 额度受限时整跑被阻塞。本脚本只验证检索链路(最关键的指标), 完全离线:

  - 使用修正后的 source_match.match_any 做同源命中判定
    (识别 raw/X.md ↔ wiki/sources/X_<hash>_摘要.md 同源, 不再系统性低估)
  - 配置 B: 纯向量检索 retrieve()
  - 配置 C: 两阶段检索 retrieve_with_rerank()

用法(在 backend 目录下运行):
  python ../evaluation/retrieval_only_eval.py --sample 30
"""
import argparse
import json
import os
import random
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_BACKEND = os.path.join(_ROOT, "backend")
for p in (os.getcwd(), _BACKEND):
    if p and p not in sys.path:
        sys.path.insert(0, p)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.config import settings  # noqa: E402

try:
    from evaluation.source_match import match_any, load_source_alias, report_alias_health  # noqa: E402
except ImportError:
    from source_match import match_any, load_source_alias, report_alias_health  # noqa: E402


def _hit_at_k(src, candidates, k):
    if not candidates:
        return False
    return match_any(src, [str(c) for c in candidates[:k]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qa-path", default=os.path.join(
        _ROOT, "datasets", "text", "qa", "qa_pairs_full.jsonl"))
    ap.add_argument("--sample", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    wiki_sources = os.path.join(_ROOT, "agri-wiki", "wiki", "sources")
    if os.path.isdir(wiki_sources):
        load_source_alias(wiki_sources)
        print(f"[retrieval] 来源别名表已加载: {wiki_sources}")
        report_alias_health("[retrieval]")

    from app.services.rag.retriever import retrieve, retrieve_with_rerank

    rows = [json.loads(l) for l in open(args.qa_path, encoding="utf-8") if l.strip()]
    random.seed(args.seed)
    sample = random.sample(rows, min(args.sample, len(rows)))
    print(f"[retrieval] 样本={len(sample)} | 向量库={settings.RAG_PERSIST_DIR or '默认'}")
    print(f"[retrieval] RAG_TOP_K={settings.RAG_TOP_K} RAG_INITIAL_K={settings.RAG_INITIAL_K}")

    stat_b = {"n": 0, "hit1": 0, "hit5": 0}
    stat_c = {"n": 0, "hit1": 0, "hit5": 0}

    for idx, row in enumerate(sample, 1):
        q, src = row.get("question", ""), row.get("source", "")
        if not q or len(q.strip()) < 4:
            continue
        try:
            docs_b = retrieve(q, top_k=5)            # B: 纯向量, top5 复测 hit@1/hit@5
            docs_c = retrieve_with_rerank(q, top_k=5, initial_k=settings.RAG_INITIAL_K)  # C: 两阶段
        except Exception as e:
            print(f"  [{idx}] 检索失败: {e}")
            continue

        cb = [d.get("source") or "" for d in docs_b]
        cc = [d.get("source") or "" for d in docs_c]

        stat_b["n"] += 1
        stat_c["n"] += 1
        if _hit_at_k(src, cb, 1):
            stat_b["hit1"] += 1
        if _hit_at_k(src, cb, 5):
            stat_b["hit5"] += 1
        if _hit_at_k(src, cc, 1):
            stat_c["hit1"] += 1
        if _hit_at_k(src, cc, 5):
            stat_c["hit5"] += 1

        if idx % 10 == 0:
            print(f"  [{idx}/{len(sample)}] processed")

    def pct(a, b):
        return round(a / b * 100, 2) if b else 0.0

    print("\n=== 离线检索质量(干净向量库) ===")
    print(f"普通RAG(B)    n={stat_b['n']}  hit@1={pct(stat_b['hit1'], stat_b['n'])}%  hit@5={pct(stat_b['hit5'], stat_b['n'])}%")
    print(f"本系统(C)     n={stat_c['n']}  hit@1={pct(stat_c['hit1'], stat_c['n'])}%  hit@5={pct(stat_c['hit5'], stat_c['n'])}%")
    print("\n说明: 配置 C 的两阶段检索(向量+BM25融合+RRF+CrossEncoder重排)预期 hit@1 高于 B。")


if __name__ == "__main__":
    main()
