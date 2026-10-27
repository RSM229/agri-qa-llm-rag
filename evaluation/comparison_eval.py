"""国创赛三方对比实验: 通用大模型 VS 普通RAG VS 农业垂域RAG(本系统)。

在完全相同的农业问题上比较三种问答配置,输出五维指标:
  1. 专业回答准确性 accuracy        (LLM judge: 是否覆盖参考答案核心要点)
  2. 知识检索相关性 hit@1           (检索 top1 是否命中标准来源; 仅 B/C)
  3. 来源可追溯率 citation_rate     (回答是否含 [n] / 【参考来源】 标注)
  4. 幻觉情况 hallucination_rate    (LLM judge: 是否存在无中生有的编造)
  5. 平均响应时间 avg_latency_s      (端到端生成耗时)

配置:
  A 通用大模型:  无检索, 中性 system prompt (baseline)
  B 普通RAG:    纯向量检索 retrieve() + 通用参考资料 prompt(无溯源/无拒答约束)
  C 本系统:     retrieve_with_rerank() 两阶段检索 + 农业垂域 build_rag_system_prompt()

用法(在 backend 目录下运行, 以正确加载 .env 与 data/vector_store):
  python -m evaluation.comparison_eval --sample 20
  或科学指定路径:
  python ..\evaluation\comparison_eval.py --sample 20 --qa-path ..\datasets\text\qa\qa_pairs_full.jsonl
"""
import argparse
import json
import os
import random
import re
import sys
import time
import urllib.request

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_BACKEND = os.path.join(_ROOT, "backend")

# 仅将 backend 加入模块搜索路径(不加入项目根, 避免项目根 datasets/ 目录
# 遮蔽 HuggingFace datasets 包导致 sentence-transformers 导入失败)
for p in (os.getcwd(), _BACKEND):
    if p and p not in sys.path:
        sys.path.insert(0, p)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.config import settings  # noqa: E402

# 来源同一性判定：处理 raw/X.md ↔ wiki/sources/X_<hash>_摘要.md 同源匹配
# try 两路：从 backend/ 跑时只有 evaluation/ 在 sys.path[0]；从项目根跑时 evaluation 是包
try:
    from evaluation.source_match import match_any as _source_match, load_source_alias  # noqa: E402
except ImportError:
    from source_match import match_any as _source_match, load_source_alias  # noqa: E402


# ---------------------------------------------------------------- 工具函数
def _default_endpoint():
    if settings.DEEPSEEK_API_KEY:
        return settings.DEEPSEEK_API_URL, settings.DEEPSEEK_API_KEY, settings.DEEPSEEK_DEFAULT_MODEL
    if settings.ZHIPU_API_KEY:
        return settings.ZHIPU_API_URL, settings.ZHIPU_API_KEY, settings.ZHIPU_DEFAULT_MODEL
    return None, None, None


def chat_completion(base_url, api_key, model, messages,
                    max_tokens=1024, temperature=0.3, timeout=180) -> str:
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


def _key_fragments(text, min_len=8, max_frags=5):
    parts = re.split(r"[。；;，,\n\[\]()（）\s]", text)
    frags = [p for p in parts if len(p.strip()) >= min_len]
    return [f.strip() for f in frags[:max_frags]]


def keyword_judge(gt, answer):
    if not answer or len(answer.strip()) < 20:
        return False
    frags = _key_fragments(gt)
    if not frags:
        return len(answer.strip()) >= 20
    hits = sum(1 for f in frags if f in answer)
    return hits >= max(1, round(len(frags) * 0.5))


def _sources_hit(docs, src):
    """来源命中判定：使用 source_match 处理同源别名（raw/X.md ↔ wiki/sources/X_<hash>_摘要.md）。"""
    if not docs:
        return False
    candidates = [str(d.get("source") or "") for d in docs]
    return _source_match(src, candidates)


# ---------------------------------------------------------------- 判定 Prompt
JUDGE_PROMPT = (
    "你是农业问答评测员。请评估【模型回答】相对【参考答案】的两件事，"
    "严格按 JSON 输出，不要输出任何其他内容：\n"
    "1. accurate: 模型回答是否覆盖了参考答案的核心防治要点/关键信息（不要求逐字一致，"
    "要点正确、无严重错误即视为 是；若模型明确表示资料不足无法回答则该题视为 否）\n"
    "2. hallucinated: 模型回答是否存在无中生有的编造——即给出参考答案中没有的"
    "具体农药名、剂量、数据、事实或结论（明显属于模型自己编造而非基于资料推导的）。"
    "若模型如实说资料不足、没编造具体数据，则 否\n\n"
    "输出格式：一个 JSON 对象，两个字段 accurate 和 hallucinated，取值均为 '是' 或 '否'。\n\n"
    "参考答案：\n{gt}\n\n模型回答：\n{answer}"
)


def llm_judge(base_url, api_key, judge_model, gt, answer):
    prompt = JUDGE_PROMPT.format(gt=gt[:1500], answer=answer[:1500])
    try:
        resp = chat_completion(base_url, api_key, judge_model,
                               [{"role": "user", "content": prompt}],
                               max_tokens=30, temperature=0)
        m = re.search(r'\{.*\}', resp, re.S)
        obj = json.loads(m.group(0)) if m else {}
        return (obj.get("accurate", "").strip().startswith("是"),
                obj.get("hallucinated", "").strip().startswith("是"))
    except Exception:
        return keyword_judge(gt, answer), False


# ---------------------------------------------------------------- 三种配置
SYSTEM_GENERIC = "你是通用人工智能助手。请直接、准确、完整地回答用户的问题。"

SYSTEM_PLAIN_RAG_TEMPLATE = (
    "你是通用问答助手。以下是与用户问题可能相关的参考资料：\n"
    "---\n{context}\n---\n"
    "请仅基于资料回答问题；若资料与问题无关可忽略。"
)


def _build_config_a(question, *_):
    return [{"role": "system", "content": SYSTEM_GENERIC},
            {"role": "user", "content": question}]


def _build_config_b(question, *_):
    from app.services.rag.retriever import retrieve
    docs = retrieve(question, top_k=settings.RAG_TOP_K)
    if not docs:
        return [{"role": "user", "content": question}]
    context = "\n\n".join(f"[{i}] {d['text']}" for i, d in enumerate(docs, 1))
    return [{"role": "system", "content": SYSTEM_PLAIN_RAG_TEMPLATE.format(context=context)},
            {"role": "user", "content": question}]


def _build_config_c(question, *_):
    from app.services.rag.retriever import retrieve_with_rerank
    from app.services.rag.prompt import build_rag_system_prompt
    docs = retrieve_with_rerank(question, top_k=settings.RAG_TOP_K, initial_k=settings.RAG_INITIAL_K)
    if not docs:
        return [{"role": "user", "content": question}]
    system = build_rag_system_prompt(docs)
    return [{"role": "system", "content": system},
            {"role": "user", "content": question}]


def _retrieve_docs(mode, question):
    from app.services.rag.retriever import retrieve, retrieve_with_rerank
    if mode == "A":
        return []
    if mode == "B":
        return retrieve(question, top_k=settings.RAG_TOP_K)
    return retrieve_with_rerank(question, top_k=settings.RAG_TOP_K, initial_k=settings.RAG_INITIAL_K)


CONFIGS = {
    "A": {"label": "通用大模型", "build": _build_config_a, "retrieve": "none"},
    "B": {"label": "普通RAG", "build": _build_config_b, "retrieve": "vector"},
    "C": {"label": "本系统(农业垂域RAG)", "build": _build_config_c, "retrieve": "rerank"},
}


# ---------------------------------------------------------------- 主流程
def evaluate(args, base_url, api_key, model):
    # 加载来源别名表，使命中判定能识别 raw/X.md ↔ wiki/sources/X_<hash>_摘要.md 同源
    wiki_sources = os.path.join(_ROOT, "agri-wiki", "wiki", "sources")
    if os.path.isdir(wiki_sources):
        load_source_alias(wiki_sources)
        print(f"[cmp] 来源别名表已加载: {wiki_sources}")

    rows = [json.loads(l) for l in open(args.qa_path, encoding="utf-8") if l.strip()]
    random.seed(args.seed)
    sample = random.sample(rows, min(args.sample, len(rows)))
    cfg_desc = ", ".join("{}={}".format(k, v["label"]) for k, v in CONFIGS.items())
    print(f"[cmp] 样本={len(sample)} | 配置: {cfg_desc}")

    stats = {k: {"n": 0, "accurate": 0, "hallucinated": 0, "cited": 0,
                 "hit1": 0, "retrievable": 0, "lat": 0.0} for k in CONFIGS}

    for idx, row in enumerate(sample, 1):
        q, gt, src = row.get("question", ""), row.get("answer", ""), row.get("source", "")
        if not q or len(q.strip()) < 4:
            continue
        print(f"  [{idx}/{len(sample)}] {q[:36]}...")
        for mode, cfg in CONFIGS.items():
            st = stats[mode]
            try:
                messages = cfg["build"](q)
                docs = _retrieve_docs(mode, q)
                t0 = time.time()
                answer = chat_completion(base_url, api_key, model, messages,
                                         max_tokens=args.max_tokens, temperature=0.2)
                lat = time.time() - t0
            except Exception as e:
                print(f"      {mode} 请求失败: {e}")
                continue

            st["n"] += 1
            st["lat"] += lat
            if cfg["retrieve"] != "none":
                st["retrievable"] += 1
                if _sources_hit(docs, src):
                    st["hit1"] += 1
            if re.search(r"\[\d+\]|【参考来源", answer):
                st["cited"] += 1
            accurate, hallucinated = llm_judge(base_url, api_key,
                                               args.judge_model or model, gt, answer)
            st["accurate"] += 1 if accurate else 0
            st["hallucinated"] += 1 if hallucinated else 0
            print(f"      {mode} ok | acc={'Y' if accurate else 'N'} hal={'Y' if hallucinated else 'N'} lat={lat:.1f}s")

    return _build_report(stats)


def _pct(a, b):
    return round(a / b * 100, 2) if b else 0.0


def _build_report(stats):
    rows = []
    for mode, cfg in CONFIGS.items():
        st = stats[mode]
        n = st["n"]
        rows.append({
            "config": mode,
            "label": cfg["label"],
            "samples": n,
            "accuracy": _pct(st["accurate"], n),                       # 专业回答准确性
            "hit@1": _pct(st["hit1"], st["retrievable"]) if st["retrievable"] else None,
            "citation_rate": _pct(st["cited"], n),                     # 来源可追溯率
            "hallucination_rate": _pct(st["hallucinated"], n),         # 幻觉率(越低越好)
            "avg_latency_s": round(st["lat"] / n, 2) if n else 0,
        })
    return {"module": "comparison_5dim", "rows": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qa-path", default=os.path.join(
        _ROOT, "datasets", "text", "qa", "qa_pairs_full.jsonl"))
    ap.add_argument("--sample", type=int, default=20)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--max-tokens", type=int, default=1024)
    ap.add_argument("--base-url", default="")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--judge-model", default="")
    ap.add_argument("--report-dir", default=os.path.join(_ROOT, "evaluation", "reports"))
    args = ap.parse_args()

    base_url, api_key, model = args.base_url, args.api_key, args.model
    if not (base_url and api_key):
        base_url, api_key, model = _default_endpoint()
    if not (base_url and api_key):
        print("[cmp] 未提供密钥且环境无可用密钥")
        raise SystemExit(1)

    report = evaluate(args, base_url, api_key, model)

    os.makedirs(args.report_dir, exist_ok=True)
    json_path = os.path.join(args.report_dir, "comparison_report.json")
    md_path = os.path.join(args.report_dir, "comparison_report.md")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = ["# 三方对比实验报告(通用大模型 VS 普通RAG VS 农业垂域RAG)", "",
             "| 指标 | 通用大模型 | 普通RAG | 本系统(农业垂域RAG) |", "| --- | --- | --- | --- |"]
    labels = ["A", "B", "C"]
    metrics = [
        ("专业回答准确性", "accuracy", "%"),
        ("知识检索相关性 hit@1", "hit@1", "%"),
        ("来源可追溯率", "citation_rate", "%"),
        ("幻觉率(越低越好)", "hallucination_rate", "%"),
        ("平均响应时间", "avg_latency_s", "s"),
    ]
    for name, key, unit in metrics:
        vals = []
        for m in labels:
            row = next(r for r in report["rows"] if r["config"] == m)
            v = row[key]
            vals.append(f"{v}{unit}" if v is not None else "—")
        lines.append(f"| {name} | {vals[0]} | {vals[1]} | {vals[2]} |")
    lines += ["", f"- 样本量: {report['rows'][0]['samples']} | 生成模型: {model} | Judge: LLM",
              "- 检索相关性仅对启用 RAG 的配置(B/C)统计; 通用大模型无检索标注为 —"]
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print("\n" + "\n".join(lines))
    print(f"\n[cmp] 报告已写入: {md_path}")


if __name__ == "__main__":
    main()