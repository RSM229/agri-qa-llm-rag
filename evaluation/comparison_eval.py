r"""三方对比实验: 通用大模型 VS 普通RAG VS 农业垂域RAG(本系统)。

在完全相同的农业问题上比较三种问答配置,输出可复核的客观指标 + LLM 判定指标:

  客观指标(程序化,不依赖任何模型判定):
    1. hit@1             检索 top1 是否命中标准来源
    2. hit@k             检索结果中是否至少有一条命中标准来源
    3. retrieval_empty   过滤后无可用资料的比例(资料不足时模型只能拒答)
    4. citation_rate     回答中是否带 [n] 编号引用
    5. citation_validity 带引用的回答里,编号是否都落在实际资料条数范围内
    6. unsupported_specifics 回答中的剂量/浓度/比例等具体数据,有多少在模型
                         实际看到的资料文本中找不到(无据具体数据率)
  LLM 判定指标:
    7. accuracy          是否覆盖参考答案核心要点
    8. hallucination_rate 是否存在无中生有的编造

配置(控制变量设计):
  A 通用大模型:  无检索 + 中性 system prompt
  B 普通RAG:    与 C 完全相同的检索链路 + 通用"参考资料"prompt(无垂域约束/无溯源要求)
  C 本系统:      retrieve_with_details(rerank=settings.RAG_RERANK) + RAG_MIN_SCORE 过滤
                + 农业垂域 build_rag_system_prompt(),与线上 /chat 完全一致

  B 与 C 的检索链路刻意保持一致,差异只在提示词,这样 prompt 的增益才可单独归因。
  重排是否启用由 settings.RAG_RERANK 决定(默认关闭),报告 meta 会如实记录。

失败即中止:
  任一生成请求或 judge 请求失败,脚本直接抛错退出(退出码 2),不再跳过该题。
  跳过会让 n 静默变小、并让失败样本被排除在分子分母之外,产生虚高指标。

运行方式:
  A. 宿主机(依赖齐全, 且有 backend/data/vector_store):
       cd backend && python -m evaluation.comparison_eval --sample 20
  B. 容器内(推荐, 与线上环境一致):
       docker run --rm -w /app \
         -v $PWD/backend:/app -v $PWD/evaluation:/app/evaluation \
         -v $PWD/datasets:/data/qa:ro -v $PWD/agri-wiki:/data/agri-wiki:ro \
         -v "C:/Users/<you>/.cache/huggingface:/root/.cache/huggingface:ro" \
         -e RAG_PERSIST_DIR=/app/data/vector_store -e HF_HUB_OFFLINE=1 \
         rag-backend python -m evaluation.comparison_eval \
           --qa-path /data/qa/text/qa/qa_pairs_full.jsonl \
           --wiki-sources /data/agri-wiki/wiki/sources \
           --base-url http://host.docker.internal:11434/v1 \
           --api-key ollama --model qwen2.5:latest --sample 5 --max-tokens 300

     两个容器内必踩的坑:
     * 项目根 datasets/ 不要挂到 /app 下。那个空目录会以 namespace package 身份
       抢占 HuggingFace 的 `datasets`, 使 sentence-transformers 导入失败;
       retriever 又把它吞成 "sentence-transformers not installed", 现象与真缺依赖
       完全一样。脚本已内置 `_preload_real_datasets()` 兜底并打印提示。
     * 镜像若未装 `datasets`(pip show datasets 无输出), 检索会在 get_store 处
       直接失败。补装请钉版本, 否则 pip 会把 huggingface-hub 升到 2.x 打坏
       transformers: pip install "datasets==2.21.0" "huggingface-hub==0.36.2"

  不带 --base-url/--api-key 时自动解析: 有效云密钥 > 本机 Ollama。.env 里
  CHANGE_ME 之类的占位符视为未配置, 不会白等人工填 key。
"""
import argparse
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_BACKEND = os.path.join(_ROOT, "backend")
if not os.path.isdir(os.path.join(_BACKEND, "app")):
    # 容器内常把 backend 直接挂成工作目录,evaluation/ 也在其中,
    # 此时 _ROOT 本身就是 backend(没有再下一层 backend/)
    if os.path.isdir(os.path.join(_ROOT, "app")):
        _BACKEND = _ROOT

# 仅将 backend 加入模块搜索路径(不加入项目根, 避免项目根 datasets/ 目录
# 遮蔽 HuggingFace datasets 包导致 sentence-transformers 导入失败)
for p in (os.getcwd(), _BACKEND):
    if p and p not in sys.path:
        sys.path.insert(0, p)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _datasets_is_shadowed() -> bool:
    """`datasets` 是否被同名空目录抢占（namespace package 的 origin 恒为 None）。"""
    import importlib.util
    try:
        spec = importlib.util.find_spec("datasets")
    except Exception:
        return False
    return spec is not None and spec.origin is None


def _preload_real_datasets():
    """绕过同名空目录对 HuggingFace `datasets` 的遮蔽。

    cwd 或 sys.path 里只要存在一个没有 __init__.py 的 `datasets` 目录（本项目
    backend/datasets 就是空目录），Python 就会把它当成 namespace package，
    抢先占住 `datasets` 这个名字；sentence-transformers 随后
    `from datasets import Dataset` 失败，而 retriever 又把该 ImportError 吞成
    "sentence-transformers not installed"，现象与真实依赖缺失完全一样，极难定位。

    这里直接在 site-packages 里定位真正的 datasets 并按文件加载，注册进
    sys.modules 后后续导入即命中缓存，与 sys.path 顺序无关。
    """
    if "datasets" in sys.modules or not _datasets_is_shadowed():
        return
    import importlib.util
    import site

    bases = []
    try:
        bases.extend(site.getsitepackages())
    except Exception:
        pass
    try:
        bases.append(site.getusersitepackages())
    except Exception:
        pass

    for base in bases:
        if not base:
            continue
        init = os.path.join(base, "datasets", "__init__.py")
        if not os.path.isfile(init):
            continue
        spec = importlib.util.spec_from_file_location(
            "datasets", init, submodule_search_locations=[os.path.dirname(init)])
        if spec is None or spec.loader is None:
            continue
        mod = importlib.util.module_from_spec(spec)
        sys.modules["datasets"] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            sys.modules.pop("datasets", None)
            continue
        print(f"[cmp] 已绕过 datasets 空目录遮蔽: {init}")
        return


_preload_real_datasets()

from app.config import settings  # noqa: E402

# 来源同一性判定：处理 raw/X.md ↔ wiki/sources/X_<hash>_摘要.md 同源匹配
# try 两路：从 backend/ 跑时只有 evaluation/ 在 sys.path[0]；从项目根跑时 evaluation 是包
try:
    from evaluation.source_match import (  # noqa: E402
        match_any as _source_match, load_source_alias, report_alias_health)
except ImportError:
    from source_match import (  # noqa: E402
        match_any as _source_match, load_source_alias, report_alias_health)


class LLMRequestError(RuntimeError):
    """生成/judge 请求失败。评测脚本不再静默降级,统一抛此异常中止。"""


# ---------------------------------------------------------------- 工具函数
_PLACEHOLDER_HINTS = ("change_me", "your_", "xxx", "placeholder", "todo", "sk-xxx")


def _looks_placeholder(key: str) -> bool:
    k = (key or "").strip()
    if len(k) < 16:
        return True
    low = k.lower()
    return any(h in low for h in _PLACEHOLDER_HINTS)


def _ollama_reachable(base_url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=timeout):
            return True
    except Exception:
        return False


def _default_endpoint():
    """解析默认端点,返回 (base_url, api_key, model, note)。

    优先级: 有效云密钥 > 本机 Ollama。云密钥为 CHANGE_ME 之类的占位符时
    视为未配置,直接回落到本地 Ollama,不必等人工填 key 才能跑通。
    """
    if not _looks_placeholder(settings.DEEPSEEK_API_KEY):
        return (settings.DEEPSEEK_API_URL, settings.DEEPSEEK_API_KEY,
                settings.DEEPSEEK_DEFAULT_MODEL, "DeepSeek(云端)")
    if not _looks_placeholder(settings.ZHIPU_API_KEY):
        return (settings.ZHIPU_API_URL, settings.ZHIPU_API_KEY,
                settings.ZHIPU_DEFAULT_MODEL, "智谱(云端)")
    ollama = settings.OLLAMA_BASE_URL
    if _ollama_reachable(ollama):
        return (ollama.rstrip("/") + "/v1", "ollama",
                settings.OLLAMA_DEFAULT_MODEL, "本机 Ollama(本地)")
    return None, None, None, ""


def chat_completion(base_url, api_key, model, messages,
                    max_tokens=1024, temperature=0.3, timeout=180, retries=1,
                    extra=None) -> str:
    """OpenAI 兼容 chat/completions 调用。失败重试后仍失败则抛 LLMRequestError。

    extra: 额外请求体字段,用于服务商专属开关(如 enable_thinking)。
    """
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if extra:
        payload.update(extra)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    body = json.dumps(payload).encode("utf-8")

    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise LLMRequestError("模型返回空内容")
            return content.strip()
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                pass
            last_err = LLMRequestError(f"HTTP {e.code} {detail}".strip())
        except Exception as e:  # 连接失败 / 超时 / 结构缺失
            last_err = LLMRequestError(f"{type(e).__name__}: {e}")
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    raise last_err


def _key_fragments(text, min_len=8, max_frags=5):
    parts = re.split(r"[。；;，,\n\[\]()（）\s]", text)
    frags = [p for p in parts if len(p.strip()) >= min_len]
    return [f.strip() for f in frags[:max_frags]]


def keyword_judge(gt, answer):
    """无 LLM 的粗筛判定。仅用于 --judge keyword 显式降级,不可用于论文结论。"""
    if not answer or len(answer.strip()) < 20:
        return False
    frags = _key_fragments(gt)
    if not frags:
        return len(answer.strip()) >= 20
    hits = sum(1 for f in frags if f in answer)
    return hits >= max(1, round(len(frags) * 0.5))


# ---------------------------------------------------------------- 客观指标
_CITE_RE = re.compile(r"\[(\d{1,2})\]")
# 剂量/浓度/比例类具体数据：数字 + 计量单位。故意不含日期单位, 避免把"2021年"算进来。
_SPECIFIC_RE = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(%|％|倍液|倍|毫升|ml|mL|克|g|千克|kg|公斤|斤|升|吨)"
)


def _cite_numbers(answer):
    return [int(x) for x in _CITE_RE.findall(answer or "")]


def _specific_numbers(answer):
    return [(n, u) for n, u in _SPECIFIC_RE.findall(answer or "")]


def _unsupported_specifics(answer, basis):
    """返回 (具体数据总数, 其中在 basis 里找不到支持的数量)。

    basis 取模型实际看到的 system 上下文(而不是完整检索文档), 因为被
    LOCAL_CONTEXT_CHARS 截断掉的部分模型看不到, 拿它当依据会低估编造。
    数字串只要能单独在 basis 中出现即视为有支持(宽松判定, 宁可漏报不误报)。
    """
    flat = re.sub(r"\s+", "", basis or "")
    total = bad = 0
    for num, unit in _specific_numbers(answer):
        total += 1
        token = (num + unit).replace(" ", "")
        if token not in flat and num not in flat:
            bad += 1
    return total, bad


def _hit_rank(docs, expected_srcs):
    """返回首个命中来源的排名(1-based),未命中返回 0。

    expected_srcs 为期望来源**列表**:自然问答集 20.5%(24/117) 的条目人工标注了
    多个同样有效的来源(如「玉米螟用天敌治」对应 玉米螟.md + 赤眼蜂.md +
    夜蛾黑卵蜂.md),检索命中其中任一条即算命中。只读单字段 `source` 会系统性低估
    (实测 hit@1 62.39% vs 多来源口径 67.52%)。
    同一性判定仍走 source_match.match_any,本函数不放宽任何匹配规则。
    """
    srcs = [s for s in (expected_srcs or []) if s]
    if not docs or not srcs:
        return 0
    for i, d in enumerate(docs, 1):
        got = str(d.get("source") or "")
        if any(_source_match(exp, [got]) for exp in srcs):
            return i
    return 0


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


def _parse_yes_no(value, field):
    v = str(value or "").strip()
    if v.startswith("是"):
        return True
    if v.startswith("否"):
        return False
    raise LLMRequestError(f"judge 字段 {field} 无法解析: {v!r}")


def llm_judge(base_url, api_key, judge_model, gt, answer, extra=None):
    """LLM 判定。任何失败都抛异常,不再静默回落 keyword_judge。

    旧实现 except 后返回 (keyword_judge(...), False),会把 judge 失败伪装成
    "无幻觉",系统性压低 hallucination_rate,属于污染结论的静默降级。
    """
    prompt = JUDGE_PROMPT.format(gt=gt[:1500], answer=answer[:1500])
    resp = chat_completion(base_url, api_key, judge_model,
                           [{"role": "user", "content": prompt}],
                           max_tokens=200, temperature=0, retries=1, extra=extra)
    m = re.search(r"\{.*\}", resp, re.S)
    if not m:
        raise LLMRequestError(f"judge 返回不含 JSON: {resp[:120]!r}")
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise LLMRequestError(f"judge 返回 JSON 非法: {e}") from e
    return (_parse_yes_no(obj.get("accurate"), "accurate"),
            _parse_yes_no(obj.get("hallucinated"), "hallucinated"))


# ---------------------------------------------------------------- 三种配置
SYSTEM_GENERIC = "你是通用人工智能助手。请直接、准确、完整地回答用户的问题。"

SYSTEM_PLAIN_RAG_TEMPLATE = (
    "你是通用问答助手。以下是与用户问题可能相关的参考资料：\n"
    "---\n{context}\n---\n"
    "请仅基于资料回答问题；若资料与问题无关可忽略。"
)

CONFIGS = {
    "A": {"label": "通用大模型", "retrieve": False},
    "B": {"label": "普通RAG", "retrieve": True},
    "C": {"label": "本系统(农业垂域RAG)", "retrieve": True},
}


def _retrieve_docs(mode, question):
    """检索一次,返回统一结构的文档列表。

    B/C 都走 retrieve_with_details(线上同一函数), 差别只有 rerank 开关,
    这样两配置的 docs 结构一致, 来源命中判定才不会读错字段。
    旧实现 B 直接用 retrieve(), 返回 {"text","metadata","score"} 嵌套结构,
    而命中判定读的是 d["source"], 导致 B 的 hit@1 恒为 0。
    """
    if not CONFIGS[mode]["retrieve"]:
        return []
    from app.services.rag.retriever import retrieve_with_details
    rerank = settings.RAG_RERANK if mode == "C" else False
    docs = retrieve_with_details(
        question,
        top_k=settings.RAG_TOP_K,
        initial_k=settings.RAG_INITIAL_K,
        rerank=rerank,
    )
    # C 与线上 /chat 一致,用同一阈值过滤低相关度噪声
    return [d for d in docs if d.get("score", 0) >= settings.RAG_MIN_SCORE]


def _build_messages(mode, question, docs):
    """按配置拼 messages。docs 由 _retrieve_docs 提供,不再重复检索。"""
    if mode == "A":
        return [{"role": "system", "content": SYSTEM_GENERIC},
                {"role": "user", "content": question}]
    if mode == "B":
        context = "\n\n".join(f"[{i}] {d['text']}" for i, d in enumerate(docs, 1))
        system = SYSTEM_PLAIN_RAG_TEMPLATE.format(context=context or "（无检索结果）")
        return [{"role": "system", "content": system},
                {"role": "user", "content": question}]
    # C: 与线上完全一致,无资料时也给出垂域 prompt(明确"资料不足")
    from app.services.rag.prompt import build_rag_system_prompt
    return [{"role": "system", "content": build_rag_system_prompt(docs)},
            {"role": "user", "content": question}]


def _index_generation():
    """读取当前索引代名,写进报告 meta 供复核。

    优先用 settings.RAG_PERSIST_DIR(线上同一配置),避免脚本对目录布局的假设
    与实际运行环境不一致时静默报 unknown。
    """
    dirs = []
    pdir = getattr(settings, "RAG_PERSIST_DIR", "") or ""
    if pdir:
        dirs.append(pdir)
    dirs.append(os.path.join(_BACKEND, "data", "vector_store"))
    for d in dirs:
        try:
            real = os.path.realpath(d)
            with open(os.path.join(d, "current.json"), encoding="utf-8") as f:
                gen = json.load(f).get("generation")
            if gen:
                return gen
            return os.path.basename(real)
        except Exception:
            continue
    return "unknown"


# ---------------------------------------------------------------- 主流程
def evaluate(args, base_url, api_key, model):
    # 加载来源别名表，使命中判定能识别 raw/X.md ↔ wiki/sources/X_<hash>_摘要.md 同源
    wiki_sources = getattr(args, "wiki_sources", "") or os.path.join(
        _ROOT, "agri-wiki", "wiki", "sources")
    if os.path.isdir(wiki_sources):
        load_source_alias(wiki_sources)
        alias_loaded = True
        print(f"[cmp] 来源别名表已加载: {wiki_sources}")
        report_alias_health("[cmp]")
    else:
        alias_loaded = False
        print(f"[cmp] 警告: 别名表目录不存在({wiki_sources}),同源命中会系统性低估")

    with open(args.qa_path, encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    random.seed(args.seed)
    sample = random.sample(rows, min(args.sample, len(rows)))
    cfg_desc = ", ".join("{}={}".format(k, v["label"]) for k, v in CONFIGS.items())
    print(f"[cmp] 样本={len(sample)} | 配置: {cfg_desc}")
    print(f"[cmp] 重排={settings.RAG_RERANK} top_k={settings.RAG_TOP_K} "
          f"initial_k={settings.RAG_INITIAL_K} min_score={settings.RAG_MIN_SCORE}")

    judge_mode = getattr(args, "judge", "llm")
    judge_model = args.judge_model or model
    if judge_mode == "llm" and not args.judge_model:
        print(f"[cmp] 注意: 未指定 --judge-model,judge 复用生成模型 {model} 自评,存在同源偏差")

    # 推理型模型(通义 qwen3.7/3.8、智谱 glm-4.5 等)默认先产出 reasoning_content,
    # token 全被思考过程吃掉后 content 返回空串,表现为"模型返回空内容"而中断整轮评测。
    # 关思考的参数各家不通用,按 base_url 自动选格式:
    #   智谱 open.bigmodel.cn  → {"thinking": {"type": "disabled"}}
    #   通义 dashscope/maas    → {"enable_thinking": False}
    #   其他                   → 通义式(通义系忽略未知字段无害,glm 需显式 thinking)
    # glm-4-flash / qwen 非思考模型带这些字段也不报错,故可安全统一注入。
    llm_extra = None
    if getattr(args, "disable_thinking", False):
        if "bigmodel" in base_url or "zhipu" in base_url:
            llm_extra = {"thinking": {"type": "disabled"}}
            print("[cmp] 已关闭模型思考模式(智谱 thinking.type=disabled)")
        else:
            llm_extra = {"enable_thinking": False}
            print("[cmp] 已关闭模型思考模式(通义 enable_thinking=false)")

    stats = {k: {"n": 0, "accurate": 0, "hallucinated": 0,
                 "cited": 0, "cited_valid": 0,
                 "spec_total": 0, "spec_unsupported": 0,
                 "hit1": 0, "hitk": 0, "retrievable": 0, "empty": 0,
                 "lat": 0.0} for k in CONFIGS}

    for idx, row in enumerate(sample, 1):
        q = row.get("question", "")
        gt = row.get("answer", "")
        # 期望来源取列表:自然集 20.5% 条目人工标注了多个同样有效的来源,
        # 只读单字段 source 会系统性低估命中率(与 natural_qa_eval.py 口径对齐)。
        srcs = row.get("sources") or ([row["source"]] if row.get("source") else [])
        if not q or len(q.strip()) < 4:
            continue
        print(f"  [{idx}/{len(sample)}] {q[:36]}...")
        for mode in CONFIGS:
            st = stats[mode]
            try:
                docs = _retrieve_docs(mode, q)
                messages = _build_messages(mode, q, docs)
                t0 = time.time()
                answer = chat_completion(base_url, api_key, model, messages,
                                         max_tokens=args.max_tokens, temperature=0.2,
                                         timeout=args.timeout, extra=llm_extra)
                lat = time.time() - t0
                if judge_mode == "llm":
                    accurate, hallucinated = llm_judge(base_url, api_key, judge_model,
                                                       gt, answer, extra=llm_extra)
                else:
                    accurate, hallucinated = keyword_judge(gt, answer), False
            except LLMRequestError as e:
                # 失败即中止: 跳过会让 n 变小并排除失败样本,指标虚高
                raise SystemExit(
                    f"[cmp] 中止: 第 {idx}/{len(sample)} 题 配置{mode} 请求失败\n"
                    f"    问题: {q[:80]}\n"
                    f"    原因: {e}"
                ) from e

            st["n"] += 1
            st["lat"] += lat

            if CONFIGS[mode]["retrieve"]:
                st["retrievable"] += 1
                if not docs:
                    st["empty"] += 1
                rank = _hit_rank(docs, srcs)
                st["hit1"] += 1 if rank == 1 else 0
                st["hitk"] += 1 if rank > 0 else 0

            cites = _cite_numbers(answer)
            if cites:
                st["cited"] += 1
                if all(1 <= c <= len(docs) for c in cites):
                    st["cited_valid"] += 1
            total, bad = _unsupported_specifics(answer, messages[0]["content"])
            st["spec_total"] += total
            st["spec_unsupported"] += bad

            st["accurate"] += 1 if accurate else 0
            st["hallucinated"] += 1 if hallucinated else 0
            print(f"      {mode} ok | acc={'Y' if accurate else 'N'} "
                  f"hal={'Y' if hallucinated else 'N'} "
                  f"cite={len(cites)} spec={bad}/{total} lat={lat:.1f}s")

    return _build_report(stats, args, model, judge_model, judge_mode, len(sample),
                         alias_loaded)


def _pct(a, b):
    return round(a / b * 100, 2) if b else None


def _now_iso():
    """带时区的时间戳。容器默认 UTC,不带偏移会让报告时间对不上本地时钟。"""
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _build_report(stats, args, model, judge_model, judge_mode, sample_n,
                  alias_loaded=True):
    rows = []
    for mode, cfg in CONFIGS.items():
        st = stats[mode]
        n = st["n"]
        # 无据具体数据率以「模型实际看到的资料文本」为基准。不检索的配置(A)
        # basis 只有通用 system prompt、不含任何数字,于是凡回答出现数字必然判
        # "无据" —— 这是恒等式(bad≡total)而非测量结果,报 100% 会把口径缺陷
        # 包装成结论。故对无检索配置一律标 None(渲染为 —),并记入 meta。
        if cfg["retrieve"]:
            spec = _pct(st["spec_unsupported"], st["spec_total"])
        else:
            spec = None
        rows.append({
            "config": mode,
            "label": cfg["label"],
            "samples": n,
            "accuracy": _pct(st["accurate"], n),
            "hit@1": _pct(st["hit1"], st["retrievable"]) if st["retrievable"] else None,
            "hit@k": _pct(st["hitk"], st["retrievable"]) if st["retrievable"] else None,
            "retrieval_empty_rate": (_pct(st["empty"], st["retrievable"])
                                     if st["retrievable"] else None),
            "citation_rate": _pct(st["cited"], n),
            "citation_validity": _pct(st["cited_valid"], st["cited"]),
            "unsupported_specifics": spec,
            "hallucination_rate": _pct(st["hallucinated"], n),
            "avg_latency_s": round(st["lat"] / n, 2) if n else None,
        })
    return {
        "module": "comparison_5dim",
        "meta": {
            "samples_requested": sample_n,
            "dataset": os.path.basename(args.qa_path),
            "seed": args.seed,
            "generation_model": model,
            "judge_model": judge_model if judge_mode == "llm" else "keyword(非LLM)",
            "judge_mode": judge_mode,
            "max_tokens": args.max_tokens,
            "rerank": settings.RAG_RERANK,
            "top_k": settings.RAG_TOP_K,
            "initial_k": settings.RAG_INITIAL_K,
            "min_score": settings.RAG_MIN_SCORE,
            "local_only": settings.LOCAL_ONLY,
            "disable_thinking": bool(getattr(args, "disable_thinking", False)),
            "prompt_variant": getattr(args, "prompt_variant", "auto"),
            "source_alias_loaded": alias_loaded,
            "index_generation": _index_generation(),
            "generated_at": _now_iso(),
            # 无检索配置的 basis 不含数字,无据具体数据率是恒等式而非测量,已置 None
            "unsupported_specifics_na": [m for m, c in CONFIGS.items() if not c["retrieve"]],
        },
        "rows": rows,
    }


_EMPTY = "—"


def _fmt(v, unit):
    return f"{v}{unit}" if v is not None else _EMPTY


def _render_md(report):
    meta = report["meta"]
    lines = [
        "# 三方对比实验报告(通用大模型 VS 普通RAG VS 农业垂域RAG)",
        "",
        "| 指标 | 通用大模型 | 普通RAG | 本系统(农业垂域RAG) |",
        "| --- | --- | --- | --- |",
    ]
    metrics = [
        ("专业回答准确性(LLM判定)", "accuracy", "%"),
        ("知识检索相关性 hit@1", "hit@1", "%"),
        ("知识检索相关性 hit@k", "hit@k", "%"),
        ("检索为空率", "retrieval_empty_rate", "%"),
        ("来源可追溯率([n]引用)", "citation_rate", "%"),
        ("引用编号有效率", "citation_validity", "%"),
        ("无据具体数据率(越低越好)", "unsupported_specifics", "%"),
        ("幻觉率(LLM判定,越低越好)", "hallucination_rate", "%"),
        ("平均响应时间", "avg_latency_s", "s"),
    ]
    for name, key, unit in metrics:
        vals = [_fmt(next(r for r in report["rows"] if r["config"] == m)[key], unit)
                for m in ("A", "B", "C")]
        lines.append(f"| {name} | {vals[0]} | {vals[1]} | {vals[2]} |")

    lines += [
        "",
        "## 口径",
        f"- 样本量: {meta['samples_requested']} | 数据集: {meta['dataset']} | seed={meta['seed']}",
        f"- 生成模型: {meta['generation_model']} | judge: {meta['judge_model']}"
        f" ({meta['judge_mode']})",
        f"- 索引: {meta['index_generation']} | 重排={meta['rerank']} | top_k={meta['top_k']}"
        f" | initial_k={meta['initial_k']} | min_score={meta['min_score']}",
        f"- LOCAL_ONLY={meta['local_only']} | 生成时间: {meta['generated_at']}",
        "",
        "## 说明",
        "- B 与 C 使用同一条检索链路,差异仅在提示词;检索类指标(hit@1/hit@k/检索为空)"
        " 对 B、C 统计,通用大模型无检索标注为 —。",
        "- 引用编号有效率 = 带 [n] 引用的回答中,编号全部落在实际资料条数范围内的比例;"
        " 无引用时为 —。",
        "- 无据具体数据率 = 回答中出现的剂量/浓度/比例等「数字+计量单位」,"
        " 在模型实际看到的资料文本中找不到对应数字的比例;无此类数据时为 —。"
        " **通用大模型组标注为 —**:该组不做检索,basis 只有通用 system prompt、"
        "不含任何数字,凡回答出现数字必然判为无据(恒等式而非测量结果),"
        "故不报百分比以免把口径缺陷包装成结论。",
        "- 幻觉率与准确性由 LLM 判定,样本量小时波动较大,结论需结合置信区间解读。",
    ]
    if meta["judge_mode"] != "llm":
        lines.append("- ⚠️ 本次为 keyword 粗筛判定,不可用于论文结论或对外引用。")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qa-path", default=os.path.join(
        _ROOT, "datasets", "text", "qa", "qa_pairs_full.jsonl"))
    ap.add_argument("--wiki-sources", default=os.path.join(
        _ROOT, "agri-wiki", "wiki", "sources"),
        help="wiki/sources 目录,用于加载 raw↔摘要同源别名表;目录不存在则跳过")
    ap.add_argument("--sample", type=int, default=20)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--max-tokens", type=int, default=1024)
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--base-url", default="")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--judge-model", default="")
    ap.add_argument("--judge", choices=["llm", "keyword"], default="llm",
                    help="判定方式;keyword 仅粗筛,结果不可对外引用")
    ap.add_argument("--prompt-variant", choices=["auto", "local", "full"], default="auto",
                    help="C 的提示词版本。auto 跟随 settings.LOCAL_ONLY(默认,与线上一致);"
                         "local=精简版+300字截断(本地小模型);full=完整版(云端大模型)")
    ap.add_argument("--disable-thinking", action="store_true",
                    help="请求体注入 enable_thinking=false。推理型模型(通义 qwen3.7/3.8、"
                         "deepseek-v4 等)默认先产出 reasoning_content,token 被思考过程吃光后 "
                         "content 返回空串,会以\"模型返回空内容\"中断评测;非通义系服务商会忽略此字段")
    ap.add_argument("--report-dir", default=os.path.join(_ROOT, "evaluation", "reports"))
    args = ap.parse_args()

    base_url, api_key = args.base_url, args.api_key
    model, auto_model = args.model, ""
    note = "命令行指定"
    if not (base_url and api_key):
        base_url, api_key, auto_model, note = _default_endpoint()
    if not (base_url and api_key):
        print("[cmp] 无可用端点: 未配置有效云密钥,且本机 Ollama 不可达。\n"
              "      可显式指定: --base-url ... --api-key ... --model ...\n"
              "      本地 Ollama: --base-url http://127.0.0.1:11434/v1 "
              "--api-key ollama --model qwen2.5:latest")
        raise SystemExit(1)
    # 用户用 --model 显式指定时优先于默认端点自带的模型名
    model = model or auto_model
    if not model:
        print("[cmp] 未指定模型名")
        raise SystemExit(1)
    print(f"[cmp] 端点: {note} | model={model}")

    # 提示词版本跟随被测模型：本地小模型用精简版(否则 700 token 输出上限下
    # 7 段式要求会让模型写到一半被截断),云端大模型用完整版。
    variant = getattr(args, "prompt_variant", "auto")
    if variant != "auto":
        settings.LOCAL_ONLY = (variant == "local")
        print(f"[cmp] 提示词版本: {variant} (LOCAL_ONLY={settings.LOCAL_ONLY})")

    report = evaluate(args, base_url, api_key, model)

    os.makedirs(args.report_dir, exist_ok=True)
    json_path = os.path.join(args.report_dir, "comparison_report.json")
    md_path = os.path.join(args.report_dir, "comparison_report.md")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = _render_md(report)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print("\n" + "\n".join(lines))
    print(f"\n[cmp] 报告已写入: {md_path}")


if __name__ == "__main__":
    main()
