"""「自然提问」检索评测：在人工编写的自然提问集上测 hit@1/3/5。

与 build_and_eval.py（模板集）的区别：
1. 数据源为 datasets/text/qa/qa_natural.jsonl（evaluation/build_natural_qa.py 生成，
   人工编写，与模板集 question 零重叠）；
2. **多来源命中判定**：每条题带 sources 列表（主来源 + 同样正确的替代页），
   命中任一即算 hit。模板集只有单一 source，判定更苛刻；
3. 同时输出 B/C 两种配置（纯向量 retrieve vs 两阶段 retrieve_with_rerank），
   沿用 retrieval_only_eval.py 的对比口径；
4. 逐条明细落盘，便于分析 miss 模式。

用法（须在容器内跑，retriever 导入链会触发数据库）：
  python /workspace/evaluation/natural_qa_eval.py [--rerank-only] [--name tag]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

BASE = Path("/workspace") if Path("/workspace").is_dir() else Path(__file__).resolve().parents[1]
BACKEND = BASE / "backend"
for p in (str(BACKEND), str(BASE)):
    if p not in sys.path:
        sys.path.insert(0, p)
os.chdir(BACKEND)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from evaluation.source_match import load_source_alias, source_key  # noqa: E402

# 项目根的 datasets/ 会遮蔽 HuggingFace 的 datasets 命名空间包，
# 从而让 sentence-transformers 导入失败（build_and_eval.py 同样处理）。
# evaluation.* 已在上面导入完毕，这里把项目根从 sys.path 摘掉，
# 只保留 backend/（app 包所在）。
sys.path = [p for p in sys.path if p and os.path.abspath(p) != str(BASE)]

QA_PATH = BASE / "datasets" / "text" / "qa" / "qa_natural.jsonl"
OUT_DIR = BASE / "outputs" / "rag-rebuild"
AGRI = BASE / "agri-wiki"

# 检索返回的 source 形如 knowledge/wiki/concepts/x.md，需还原为磁盘路径
_SRC_CACHE: dict = {}


def _norm(s: str) -> str:
    s = re.sub(r"<!--.*?-->", "", s or "", flags=re.S)
    s = re.sub(r"[*_`>#|\-]", "", s)
    return re.sub(r"\s+", "", s)


def _page_text(src: str) -> str:
    """读取检索结果 source 对应的页面原文（带缓存），用于 answer@k 判定。"""
    if src in _SRC_CACHE:
        return _SRC_CACHE[src]
    rel = re.sub(r"^knowledge/", "", str(src).replace("\\", "/"))
    text = ""
    for cand in (AGRI / rel, BASE / rel):
        if cand.is_file():
            try:
                text = cand.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                text = ""
            break
    _SRC_CACHE[src] = text
    return text


def _answer_available(src: str, keys, need: int = 2) -> bool:
    """返回页是否真实包含足够多的答案关键实体（默认 >=2 个）。"""
    if not keys:
        return False
    n = _norm(_page_text(src))
    if not n:
        return False
    return sum(1 for k in keys if _norm(k) in n) >= need


def _hit(keys_expected, got_keys, k):
    """多来源命中判定：期望集合与 top-k 实得集合有交集即命中。"""
    top = set(got_keys[:k])
    return bool(top & keys_expected)


def _answer_at(docs, keys, k, need: int = 2):
    """answer@k：top-k 中任一页真实包含答案关键实体即算可得。"""
    return any(_answer_available(d.get("source", ""), keys, need) for d in docs[:k])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qa-path", default=str(QA_PATH))
    ap.add_argument("--name", default="natural")
    ap.add_argument("--rerank-only", action="store_true", help="只跑两阶段（省一半时间）")
    ap.add_argument("--initial-k", type=int, default=None, help="默认取 settings.RAG_INITIAL_K")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    from app.config import settings
    from app.services.rag.retriever import retrieve, retrieve_with_rerank

    initial_k = args.initial_k or settings.RAG_INITIAL_K

    # 别名表：让 raw/X.md 与 wiki/sources/X_<hash>_摘要.md 判为同源
    wiki_sources = BASE / "agri-wiki" / "wiki" / "sources"
    alias = load_source_alias(str(wiki_sources))
    print(f"[nat] 来源别名表 = {len(alias)} 条")
    print(f"[nat] 生产配置: RAG_TOP_K={settings.RAG_TOP_K} RAG_INITIAL_K={settings.RAG_INITIAL_K} "
          f"RAG_RERANK={settings.RAG_RERANK} NAMED_SUBJECT_MODE={os.environ.get('RAG_NAMED_SUBJECT_MODE', 'soft(默认)')}")

    rows = [json.loads(l) for l in Path(args.qa_path).read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"[nat] 自然提问集 = {len(rows)} 条")

    stat = {"B": Counter(), "C": Counter()}   # B=纯向量, C=两阶段重排
    records = []
    t_b = t_c = 0.0

    for i, row in enumerate(rows, 1):
        q = str(row.get("question", "")).strip()
        srcs = row.get("sources") or ([row["source"]] if row.get("source") else [])
        akeys = row.get("answer_keys") or []
        if not q or not srcs:
            continue
        exp_keys = {source_key(s) for s in srcs if source_key(s)}

        t0 = time.perf_counter()
        docs_b = retrieve(q, top_k=5)
        t_b += time.perf_counter() - t0

        docs_c = []
        t0 = time.perf_counter()
        docs_c = retrieve_with_rerank(q, top_k=5, initial_k=initial_k)
        t_c += time.perf_counter() - t0

        kb = [source_key(d.get("source", "")) for d in docs_b]
        kc = [source_key(d.get("source", "")) for d in docs_c]
        rec = {"id": row.get("id"), "question": q, "type": row.get("type"),
               "sources": srcs, "answer_keys": akeys, "B": {}, "C": {}}
        for tag, keys, docs in (("B", kb, docs_b), ("C", kc, docs_c)):
            for k in (1, 3, 5):
                h = _hit(exp_keys, keys, k)
                stat[tag][f"hit{k}"] += int(h)
                rec[tag][f"hit{k}"] = h
                a = _answer_at(docs, akeys, k)
                stat[tag][f"ans{k}"] += int(a)
                rec[tag][f"ans{k}"] = a
            rec[tag]["got"] = [d.get("source", "") for d in docs]
            rec[tag]["got_keys"] = keys
        stat["B"]["n"] += 1
        stat["C"]["n"] += 1
        records.append(rec)
        if i % 10 == 0:
            print(f"[nat] {i}/{len(rows)}", flush=True)

    n = stat["C"]["n"]
    summary = {
        "name": args.name,
        "qa_path": str(args.qa_path),
        "samples": n,
        "alias_entries": len(alias),
        "initial_k": initial_k,
        "config": {
            "B_纯向量": {f"hit@{k}": round(stat["B"][f"hit{k}"] / n * 100, 2) for k in (1, 3, 5)},
            "C_两阶段重排": {f"hit@{k}": round(stat["C"][f"hit{k}"] / n * 100, 2) for k in (1, 3, 5)},
        },
        "answer_availability": {
            "B_纯向量": {f"answer@{k}": round(stat["B"][f"ans{k}"] / n * 100, 2) for k in (1, 3, 5)},
            "C_两阶段重排": {f"answer@{k}": round(stat["C"][f"ans{k}"] / n * 100, 2) for k in (1, 3, 5)},
        },
        "avg_latency_ms": {"B": round(t_b / n * 1000, 1), "C": round(t_c / n * 1000, 1)},
        "type_breakdown": dict(Counter(r["type"] for r in records)),
    }
    # 按题型的 C 配置 hit@1 / answer@1 细分（用于论文分析哪类问题弱）
    by_type = {}
    for r in records:
        c = by_type.setdefault(r["type"], Counter())
        c["n"] += 1
        c["hit1"] += int(r["C"]["hit1"])
        c["hit3"] += int(r["C"]["hit3"])
        c["ans1"] += int(r["C"]["ans1"])
        c["ans3"] += int(r["C"]["ans3"])
    summary["type_hit_C"] = {
        t: {"n": c["n"],
            "hit@1": round(c["hit1"] / c["n"] * 100, 2),
            "hit@3": round(c["hit3"] / c["n"] * 100, 2),
            "answer@1": round(c["ans1"] / c["n"] * 100, 2),
            "answer@3": round(c["ans3"] / c["n"] * 100, 2)}
        for t, c in by_type.items()
    }

    out = Path(args.out or (OUT_DIR / f"natural_{args.name}.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "records": records}, ensure_ascii=False, indent=1),
                   encoding="utf-8")

    print("\n=== 自然提问集检索质量（人工编写，非模板生成）===")
    print(f"样本 n={n}")
    print("  指标说明: hit@k = 严格来源匹配（学术口径）"
          " | answer@k = 返回页真实含答案关键实体（用户口径）")
    for tag, label in (("B", "普通RAG(B) 纯向量"), ("C", "本系统(C) 两阶段重排")):
        cfg_key = "B_纯向量" if tag == "B" else "C_两阶段重排"
        c = summary["config"][cfg_key]
        a = summary["answer_availability"][cfg_key]
        print(f"  {label:<24} hit@1={c['hit@1']:>6}%  hit@3={c['hit@3']:>6}%  hit@5={c['hit@5']:>6}%"
              f"  | answer@1={a['answer@1']:>6}%  answer@3={a['answer@3']:>6}%"
              f"  延迟={summary['avg_latency_ms'][tag]}ms")

    # hit 与 answer 的差值即「检索到了正确内容、但不是标注的那一页」的规模
    for tag, label in (("B", "纯向量"), ("C", "两阶段重排")):
        cfg_key = "B_纯向量" if tag == "B" else "C_两阶段重排"
        gap1 = round(summary["answer_availability"][cfg_key]["answer@1"]
                     - summary["config"][cfg_key]["hit@1"], 2)
        print(f"  [{label}] answer@1 - hit@1 = {gap1:+.2f} 个点"
              f"（>0 表示存在多页均可正确作答、单一来源匹配低估的情形）")

    print("\n  按题型（C 配置）:")
    for t, v in sorted(summary["type_hit_C"].items(), key=lambda x: x[1]["answer@1"]):
        print(f"    {t:<8} n={v['n']:<3} hit@1={v['hit@1']:>6}%  hit@3={v['hit@3']:>6}%"
              f"  | answer@1={v['answer@1']:>6}%  answer@3={v['answer@3']:>6}%")

    # 真正的失败案例：answer@1 也不成立，才是需要改进的检索缺陷
    true_fail = [r for r in records if not r["C"]["ans1"]]
    print(f"\n  真失败（C 配置 answer@1 不成立）{len(true_fail)} 条:")
    for r in true_fail:
        top1 = (r["C"]["got"][0] if r["C"]["got"] else "")
        print(f"    [{r['id']}] ({r['type']}) {r['question'][:32]}")
        print(f"        期望={Path(r['sources'][0]).stem} | 实得top1={Path(top1).stem[:36]}"
              f" | answer@3={r['C']['ans3']} answer@5={r['C']['ans5']}")
    print(f"\n报告 -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
