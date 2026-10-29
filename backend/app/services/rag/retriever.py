"""检索服务:从本地向量存储中检索最相关的文档块。

一阶段采用「向量 + 词面」混合召回：纯向量检索对短查询（如只写「白叶枯病」）
和低频病虫害名很弱——实测这类查询 recall@20 仅 2/20，返回的是语义相近的
「香蕉枯萎病」；补一路字符二元组 BM25（中文无需分词）后明显改善。
两路结果用 RRF（倒数排名融合）合并，避免两套分数量纲不一致。
"""
import logging
import math
import os
import re
from collections import Counter, defaultdict
from typing import List, Dict, Any, Optional, Tuple

import numpy as np

# 强制离线:embedding 模型已在构建索引时下载到本地缓存,避免运行时联网校验
os.environ.setdefault("HF_HUB_OFFLINE", "1")

# 记录 import 失败的真实原因。踩过的坑: 镜像缺 datasets 时 sentence_transformers
# 在 model_card.py 顶层 `from datasets import Dataset` 就失败, 表现为
# ImportError("cannot import name 'Dataset' from 'datasets' ...") 或干脆
# ModuleNotFoundError, 而下面的 get_store 只会说 "sentence-transformers not installed",
# 排查时极易误判成"没装向量库"。保留原始信息供 /api/health 与日志定位。
try:
    from sentence_transformers import SentenceTransformer
except ImportError as _exc:
    SentenceTransformer = None
    _EMBED_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"
else:
    _EMBED_IMPORT_ERROR = ""

try:
    from sentence_transformers import CrossEncoder
except ImportError:
    CrossEncoder = None

from .indexer import DEFAULT_PERSIST_DIR, EMBED_MODEL
from .vector_store import LocalVectorStore, active_directory
from .text_cleaning import clean_retrieval_text
from .evidence import source_years
from .embedding import get_embedding_model

# ---- 检索行为开关 ----
# import 期从环境变量读取默认值；运行期解析允许同名环境变量覆盖（无需重启即可切换，
# 修复 import 期常量导致 `docker compose run -e` 不生效的问题），但模块全局一旦被显式
# 修改（测试 patch / 代码内覆盖）则以全局为准，保证 A/B 对照与单元测试意图不被环境干扰。
_RERANK_MODEL = os.environ.get("RAG_RERANK_MODEL", "BAAI/bge-reranker-base")
# 混合召回开关：0 则退回纯向量检索（对照实验用）
_HYBRID_RAW = os.environ.get("RAG_HYBRID", "1")
_HYBRID_ENABLED = _HYBRID_RAW.lower() not in ("0", "false", "no")
# 「命名主体」候选的处理方式：
#   soft（默认）= 命名主体排前，其余候选按原融合序补后（raw 情报仍可进 top-k）
#   hard         = 旧行为，直接用命名主体替换整个候选池（会剔除全部 raw 情报）
#   none         = 完全不做命名主体优先，保持 RRF 融合原序（用于检验该机制价值）
# 设为 hard 可复现 2026-10-13 之前的行为，用于 A/B 对照与回退。
_NAMED_SUBJECT_MODE = os.environ.get("RAG_NAMED_SUBJECT_MODE", "soft").strip().lower()
# RRF 平滑常数，经验值 60
_RRF_K = 60

logger = logging.getLogger(__name__)

# import 期解析出的「默认值」，用于判断模块全局是否被显式修改（patch）。
_HYBRID_ENABLED_DEFAULT = _HYBRID_ENABLED
_NAMED_SUBJECT_MODE_DEFAULT = _NAMED_SUBJECT_MODE
_RERANK_MODEL_DEFAULT = _RERANK_MODEL


def _resolve_hybrid_enabled() -> bool:
    env_val = os.environ.get("RAG_HYBRID")
    if env_val is None or _HYBRID_ENABLED != _HYBRID_ENABLED_DEFAULT:
        return _HYBRID_ENABLED
    return env_val.lower() not in ("0", "false", "no")


def _resolve_named_subject_mode() -> str:
    env_val = os.environ.get("RAG_NAMED_SUBJECT_MODE")
    if env_val is None or _NAMED_SUBJECT_MODE != _NAMED_SUBJECT_MODE_DEFAULT:
        return _NAMED_SUBJECT_MODE
    return env_val.strip().lower()


def _resolve_rerank_model() -> str:
    env_val = os.environ.get("RAG_RERANK_MODEL")
    if env_val is None or _RERANK_MODEL != _RERANK_MODEL_DEFAULT:
        return _RERANK_MODEL
    return env_val

_retriever_cache: dict = {}
_reranker_cache: dict = {}
_bm25_cache: dict = {}


def _cache_put(cache, key, value):
    cache[key] = value
    while len(cache) > 4:
        del cache[next(iter(cache))]


def _store_revision(store):
    return (getattr(store, 'disk_signature', None), store.count(),
            id(getattr(store, '_docs', None)))


def _servable_indices(store):
    """Fail closed for revoked, deleted or superseded database knowledge."""
    from .indexer import is_servable
    from uuid import UUID
    identifiers = {}
    allowed = set()
    for i, doc in enumerate(store._docs):
        meta = doc.get('metadata') or {}
        if not is_servable(meta):
            continue
        if str(doc.get('id', '')).startswith('structured:') and 'status' not in meta:
            continue  # Legacy structured snapshots lack publication provenance.
        kid = meta.get('knowledge_id')
        # Legacy imported chunks must be republished with traceable DB metadata.
        if not kid and str(doc.get('id', '')).startswith('kb:'):
            candidate = doc['id'].split(':')[1]
            try:
                UUID(candidate)
                kid = candidate
            except ValueError:
                pass
        if str(doc.get('id', '')).startswith('doc:'):
            continue
        if kid:
            identifiers[i] = (kid, meta.get('version'))
        else:
            allowed.add(i)
    if identifiers:
        from app.database import SessionLocal
        from app.models.db_models import Knowledge
        with SessionLocal() as db:
            current = {}
            ids = sorted({kid for kid, _ in identifiers.values()})
            for start in range(0, len(ids), 500):
                current.update(db.query(Knowledge.id, Knowledge.version).filter(
                    Knowledge.id.in_(ids[start:start + 500]), Knowledge.status == 'published').all())
        allowed.update(i for i, (kid, version) in identifiers.items()
                       if version is not None and current.get(kid) == version)
    return allowed


def _bigrams(text: str) -> List[str]:
    """字符二元组，用于中文词面匹配（无需分词器）。"""
    cleaned = re.sub(r"\s+", "", text or "")
    if len(cleaned) < 2:
        return [cleaned] if cleaned else []
    return [cleaned[i:i + 2] for i in range(len(cleaned) - 1)]


class _BM25:
    """倒排索引 + BM25，对字符二元组建索引。"""

    def __init__(self, docs: List[Dict[str, Any]], k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b
        self.n = len(docs)
        self.postings: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
        self.doc_len: List[int] = []
        df: Counter = Counter()

        for i, d in enumerate(docs):
            tf = Counter(_bigrams(clean_retrieval_text(str(d.get("text") or ""))))
            self.doc_len.append(sum(tf.values()) or 1)
            for term, freq in tf.items():
                self.postings[term].append((i, freq))
                df[term] += 1

        self.avgdl = sum(self.doc_len) / self.n if self.n else 1.0
        self.idf = {t: math.log(1.0 + (self.n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def search(self, query: str, top_k: int = 20) -> List[Tuple[int, float]]:
        terms = set(_bigrams(query))
        if not terms or not self.n:
            return []
        scores = np.zeros(self.n, dtype=np.float32)
        for term in terms:
            idf = self.idf.get(term)
            if idf is None:
                continue
            for i, freq in self.postings[term]:
                dl = self.doc_len[i]
                scores[i] += idf * freq * (self.k1 + 1) / (
                    freq + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
        if not scores.any():
            return []
        top = np.argsort(-scores)[:top_k]
        return [(int(i), float(scores[i])) for i in top if scores[i] > 0]


def _get_bm25(store: LocalVectorStore) -> _BM25:
    """按存储目录缓存 BM25 索引，向量库换代时自动失效。"""
    key = store.persist_dir
    cached = _bm25_cache.get(key)
    if cached is not None and cached[0] == _store_revision(store):
        return cached[1]
    index = _BM25(store._docs)
    _cache_put(_bm25_cache, key, (_store_revision(store), index))
    return index


def _vector_candidates(query: str, store: LocalVectorStore, model, pool: int,
                       allow_historical: bool, query_embedding=None) -> List[Dict[str, Any]]:
    qv = query_embedding if query_embedding is not None else model.encode(
        [query], normalize_embeddings=True, convert_to_numpy=True)
    return store.query(qv[0], top_k=pool, allow_historical=allow_historical)


def _fuse(vector_hits: List[Dict[str, Any]],
           lexical_hits: List[Tuple[int, float]],
           store: LocalVectorStore,
           limit: int) -> List[Dict[str, Any]]:
    """RRF 融合向量与词面两路召回结果，返回带 fused_score 的候选列表。"""
    pool: Dict[int, Dict[str, Any]] = {}
    fused: Dict[int, float] = defaultdict(float)

    for rank, hit in enumerate(vector_hits):
        idx = hit.get("idx")
        if idx is None:
            continue
        pool[idx] = dict(hit)
        pool[idx]['score_kind'] = 'cosine'
        fused[idx] += 1.0 / (_RRF_K + rank + 1)

    for rank, (idx, lex_score) in enumerate(lexical_hits):
        if idx < 0 or idx >= len(store._docs):
            continue
        if idx not in pool:
            doc = store._docs[idx]
            pool[idx] = {"idx": idx, "text": doc["text"], "metadata": doc["metadata"], "score": 0.0,
                         "score_kind": "unverified"}
        pool[idx]["lexical_score"] = round(lex_score, 4)
        fused[idx] += 1.0 / (_RRF_K + rank + 1)

    for idx, item in pool.items():
        item["fused_score"] = round(fused[idx], 6)

    ordered = sorted(pool.values(), key=lambda x: x["fused_score"], reverse=True)
    return ordered[:limit]


def _score_lexical_candidates(query, candidates, store, model, query_embedding=None):
    """Keep ranking scores separate; lexical-only hits need actual cosine evidence."""
    pending = [item for item in candidates if item.get('score_kind') == 'unverified']
    if not pending or model is None or getattr(store, '_vectors', None) is None:
        return
    try:
        embedding = query_embedding if query_embedding is not None else model.encode(
            [query], normalize_embeddings=True, convert_to_numpy=True)
        query_vector = np.array(embedding[0], dtype=np.float32, copy=True)
        query_vector /= np.linalg.norm(query_vector) + 1e-12
        scores = store._vectors[[item['idx'] for item in pending]] @ query_vector
        for item, score in zip(pending, scores):
            if np.isfinite(score):
                item['score'] = round(float(score), 4)
                item['score_kind'] = 'cosine'
    except Exception as exc:
        # No semantic evidence means score stays zero; a reranker can still evaluate it.
        logger.warning('词面候选相关度核验失败: %s', exc)


def embedder_status() -> Tuple[bool, str]:
    """向量化后端是否可用,以及不可用的原因。

    只反映 import 是否成功,不加载模型、不读权重,health 路径零额外开销。
    注意: 返回 True 不等于模型权重存在——权重缺失要到首次检索才暴露,那是另一类故障。
    """
    if SentenceTransformer is None:
        return False, _EMBED_IMPORT_ERROR or "sentence-transformers 未安装"
    return True, ""


def get_store(
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
):
    key = (persist_dir, embed_model)
    if key in _retriever_cache:
        store, model = _retriever_cache[key]
        if store.persist_dir != active_directory(persist_dir) or store.disk_signature != store.current_disk_signature():
            store = LocalVectorStore(persist_dir, embed_model)
            _cache_put(_retriever_cache, key, (store, model))
        return store, model

    if SentenceTransformer is None:
        detail = _EMBED_IMPORT_ERROR or "包未安装"
        raise ImportError(
            "sentence-transformers 不可用 (" + detail + ")。"
            "若报的是 datasets 相关错误, 说明镜像缺少 datasets 包: "
            "sentence_transformers 的 model_card.py 顶层执行 "
            "`from datasets import Dataset`, 缺包会导致整包导入失败, "
            "进而使检索静默退化为纯大模型作答。"
        )

    store = LocalVectorStore(persist_dir, embed_model)
    model = get_embedding_model(embed_model, SentenceTransformer)
    model.max_seq_length = 512
    _cache_put(_retriever_cache, key, (store, model))
    return store, model


def _enrich_metadata(meta: Dict[str, Any]) -> Dict[str, Any]:
    """根据 source 路径补全缺失的结构化字段(作物/病虫害/标题)。

    现有向量索引中 wiki 文档未带 crop/pest_disease 顶层字段,这里在
    检索/引用时从路径结构推导,使来源溯源与按作物/病虫害过滤可用。
    - title: 一律取文件名主干(安全,始终可用)
    - pest_disease: 仅当文件位于 entities 目录下时推断(entities 为病虫害词条)
    - crop: 仅当路径符合 entities/<作物>/<病虫害>.md 时才推断,避免误判
    返回原始 dict 的副本,不修改向量存储中的数据。
    """
    src = str(meta.get("source") or "").replace("\\", "/")
    if not src:
        return meta

    segs = src.split("/")
    stem = os.path.splitext(os.path.basename(src))[0]
    if stem and stem != src:
        if not meta.get("title"):
            meta["title"] = stem
        if not meta.get("pest_disease") and "entities" in segs:
            idx = segs.index("entities")
            if idx + 1 < len(segs) and len(segs) >= idx + 3 and segs[idx + 2].endswith(".md"):
                meta["pest_disease"] = stem

    if not meta.get("crop") and "entities" in segs:
        idx = segs.index("entities")
        if idx + 2 == len(segs) - 1:
            crop = segs[idx + 1]
            if crop:
                meta["crop"] = crop
    return meta


# 命名主体匹配用的病害词表：从索引中已标注 pest_disease 的块收集权威病害名，
# 用于为未标注的 raw 原始情报块在检索时「推导」所属病害主体，使命名主体优先
# 机制对 raw 层同样生效（此前 raw 3590 块 0 标注，机制形同虚设）。
_LEXICON_CROP_MAXLEN = 4
_lexicon_cache: dict = {}


def _build_disease_lexicon(store) -> Dict[str, Any]:
    """从索引元数据收集病害词表（全名 / 去作物前缀核心名 / 作物名）。

    - fulls: 所有已标注的 pest_disease 全名（含作物前缀，如「小麦条锈病」）
    - core_to_full: 去作物前缀后的核心名 -> 全名（如「条锈病」->「小麦条锈病」）
    - crops: 索引中出现过的作物名，推导时用于剥离前缀
    仅扫描一次并缓存（按存储目录 + 文档数失效）。
    """
    crops: set = set()
    fulls: set = set()
    for d in store._docs:
        m = (d.get("metadata") or {}) if isinstance(d, dict) else {}
        pd = str(m.get("pest_disease") or "").strip()
        c = str(m.get("crop") or "").strip()
        if pd:
            fulls.add(pd)
        if c and len(c) <= _LEXICON_CROP_MAXLEN:
            crops.add(c)
    core_to_full: Dict[str, str] = {}
    for pd in fulls:
        for part in pd.split("和"):
            core = part
            for c in crops:
                if core.startswith(c) and len(core) > len(c) and len(core[len(c):]) >= 2:
                    core = core[len(c):]
                    break
            if core and len(core) >= 2:
                existing = core_to_full.get(core)
                if existing is None or len(pd) > len(existing):
                    core_to_full[core] = pd
    return {"fulls": fulls, "core_to_full": core_to_full, "crops": crops}


def _get_disease_lexicon(store) -> Dict[str, Any]:
    # 兼容测试用的 SimpleNamespace 等非真实存储（无 persist_dir 属性）
    key = getattr(store, "persist_dir", None) or id(store)
    cached = _lexicon_cache.get(key)
    if cached is not None and cached[0] == _store_revision(store):
        return cached[1]
    lex = _build_disease_lexicon(store)
    _cache_put(_lexicon_cache, key, (_store_revision(store), lex))
    return lex


def _match_subject_in_text(text: str, lexicon: Dict[str, Any]) -> str:
    """在文本中匹配词表中的病害名，返回对应的权威全名（无则空串）。"""
    if not text or not lexicon:
        return ""
    best = ""
    for pd in lexicon["fulls"]:
        if pd and pd in text and len(pd) > len(best):
            best = pd
    for core, full in lexicon["core_to_full"].items():
        if core and core in text and len(full) > len(best):
            best = full
    return best


def _subject_name(meta: Dict[str, Any], text: str, lexicon: Dict[str, Any]) -> str:
    """返回块的病害主体名：优先用已标注元数据，否则从文本按词表推导。"""
    name = str(meta.get("pest_disease") or "").strip()
    if name:
        return name
    return _match_subject_in_text(text or "", lexicon)


def _matches_named_subject(query: str, meta: Dict[str, Any], text: str = "",
                           lexicon: Dict[str, Any] = None) -> bool:
    """Match explicit pest metadata, including a source's combined disease title.

    若块自身未标注 pest_disease（如 raw 原始情报），则从文本按词表推导病害
    主体，使命名主体优先对 raw 层同样生效。

    候选名 = 全名 + （满足护栏的）去作物前缀核心名。护栏：仅当作物前缀确实
    出现在 query（限定到该作物），或 query 正好是核心名时，才允许用核心名
    匹配；否则「小麦纹枯病」会误命中「水稻纹枯病」的块（共享核心名 纹枯病），
    造成跨作物 / 跨主体的错误优先。前缀须 >=2 字，避免「玉米螟」误剥成「螟」
    误命中「玉米桃蛀螟」。
    """
    name = str(meta.get("pest_disease") or "").strip()
    if not name and lexicon:
        name = _match_subject_in_text(text or "", lexicon)
    if not name:
        return False

    # 确定用于剥离作物前缀的作物：优先 meta.crop；否则从词表推导
    strip_crop = str(meta.get("crop") or "").strip()
    if not strip_crop and lexicon:
        for c in lexicon["crops"]:
            if c and name.startswith(c) and len(name) > len(c) and len(name[len(c):]) >= 2:
                strip_crop = c
                break

    # 候选名：全名 + 满足护栏的核心名。护栏：仅当作物前缀出现在 query，或
    # query 正好是核心名时，才允许用核心名匹配，避免跨作物误命中
    # （如「小麦纹枯病」误命中「水稻纹枯病」共享核心名 纹枯病）。
    candidates = [name]
    if strip_crop and name.startswith(strip_crop) and len(name) > len(strip_crop) \
            and len(name[len(strip_crop):]) >= 2:
        core = name[len(strip_crop):]
        if strip_crop in query or query.strip().rstrip("？?。") == core:
            candidates.append(core)

    for cand in candidates:
        if cand and (cand in query or any(p in query for p in cand.split("和"))):
            return True
    return False


def retrieve(
    query: str,
    top_k: int = 5,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
    filter_metadata: Optional[Dict[str, Any]] = None,
    use_lexical: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    """检索与 query 最相关的 top_k 文档。返回 [{"text","metadata","score"}]。

    一阶段混合召回（向量 + BM25 字符二元组），召回池取 ``max(top_k*4, 20)``，
    再按 RRF 融合排序取前 top_k。
    """
    store, model = get_store(persist_dir, embed_model)
    if store.count() == 0:
        return []

    pool = max(top_k * 4, 20)
    allowed = _servable_indices(store)
    # 抽取 query 中的明确年份（带不带「年」字都识别，与下方 historical_question 判定保持一致）
    requested_years = set(re.findall(r'(?:19|20)\d{2}', query))
    # 指定年份必须有明确年份依据，未知年份不能代替。
    year_match = {i for i, d in enumerate(store._docs)
                  if requested_years and source_years(d.get('metadata') or {}) & requested_years}
    if requested_years:
        allowed &= year_match
    historical_question = bool(re.search(r'(?:19|20)\d{2}年?|历史|往年|去年|前年|当年|过去|回顾', query))
    if not historical_question:
        allowed = {i for i in allowed if not (store._docs[i].get('metadata') or {}).get('historical_only')}
    if filter_metadata:
        allowed = {i for i in allowed if all(
            _enrich_metadata(dict(store._docs[i].get('metadata') or {})).get(k) == v
            for k, v in filter_metadata.items())}
    if not allowed:
        return []
    query_embedding = (model.encode([query], normalize_embeddings=True, convert_to_numpy=True)
                       if model is not None and getattr(store, '_vectors', None) is not None else None)
    vector_hits = _vector_candidates(query, store, model, store.count(),
                                     allow_historical=historical_question, query_embedding=query_embedding)
    # Rank both paths within the complete allowed corpus before truncating.
    vector_hits = [hit for hit in vector_hits if hit['idx'] in allowed][:pool]

    if use_lexical is None:
        use_lexical = _resolve_hybrid_enabled()
    lexical_hits: List[Tuple[int, float]] = []
    if use_lexical:
        try:
            lexical_hits = _get_bm25(store).search(query, top_k=store.count())
            lexical_hits = [(idx, score) for idx, score in lexical_hits if idx in allowed][:pool]
        except Exception as e:  # pragma: no cover - 词面索引异常不应影响问答
            logger.warning("词面检索失败，回退纯向量检索: %s", e)

    merged = _fuse(vector_hits, lexical_hits, store, limit=pool)
    _score_lexical_candidates(query, merged, store, model, query_embedding)
    # Lexical candidates must obey the same temporal policy as vector candidates.
    if not historical_question:
        merged = [r for r in merged if not r.get('metadata', {}).get('historical_only')]

    # 显式元数据条件必须遵守，无匹配时返回空。
    # 过滤基于补全后的元数据,使按作物/病虫害过滤对仅含路径信息的 wiki 文档同样生效
    if filter_metadata:
        filtered = [
            r for r in merged
            if all(_enrich_metadata(dict(r.get("metadata") or {})).get(k) == v
                   for k, v in filter_metadata.items())
        ]
        merged = filtered

    # 病害词表（从已标注块收集），使 raw 原始情报也能按文本推导命名主体
    lexicon = _get_disease_lexicon(store)

    # 命名主体优先：优先命中所查询病害的「专属」块。vetted 元数据缺失时
    # （raw 层 3590 块原本 0 标注），改用词表从块文本推导病害主体，让 raw
    # 情报也能被优先命中，而非只能作为宽泛兜底。
    # hard 模式用于复现旧行为（pre-10-23）：旧实现没有文本推导，raw 块不会被
    # 识别为命名主体，故 hard 模式下不传词表（不推导），保证可精确复现。
    subj_mode = _resolve_named_subject_mode()
    subj_lexicon = None if subj_mode == "hard" else lexicon
    specific = [r for r in merged
                if _matches_named_subject(query, r.get('metadata') or {}, r.get('text', ''), subj_lexicon)
                and _year_ok_for_historical(r.get('metadata') or {}, historical_question, requested_years)]
    if specific and subj_mode != "none":
        if subj_mode == "hard":
            # 旧行为（2026-10-13 前）：命名主体直接替换整个候选池。
            merged = specific
        else:
            # 软优先。原实现 `merged = specific` 会把候选池整体砍到只剩
            # 带 pest_disease 元数据的块；而该元数据仅由 knowledge-meta 注入，
            # 全库 7927 块中只有 151 块（1.9%）具备，且**全部在 wiki 层，
            # raw 层 3590 块一个都没有**。后果是概念页/词条页一进召回池，
            # 所有 raw 原始情报被整体剔除，top-k 坍缩。现已为 raw 增加「文本
            # 推导命名主体」：raw 块若文本含所查病害名即进入 specific，但仍按
            # 软优先（specific 排前、其余按原序补后）保留兜底，不退化。
            _specific_ids = {id(r) for r in specific}
            merged = specific + [r for r in merged if id(r) not in _specific_ids]

    merged = _cover_comparison_subjects(query, merged, top_k, lexicon)

    out = []
    for r in merged[:top_k]:
        meta = _enrich_metadata(dict(r.get("metadata") or {}))
        if not meta.get("pest_disease"):
            derived = _match_subject_in_text(r.get("text", ""), lexicon)
            if derived:
                meta["pest_disease"] = derived
        out.append({
            "text": clean_retrieval_text(r["text"]),
            "source": meta.get("source", ""),
            "type": meta.get("type", ""),
            "score": r.get("score", 0.0),
            "lexical_score": r.get("lexical_score", 0.0),
            "fused_score": r.get("fused_score", 0.0),
            "metadata": meta,
        })
    return out


def _get_reranker(model_name: Optional[str] = None):
    """加载 CrossEncoder 重排序模型,失败返回 None。"""
    if CrossEncoder is None:
        return None
    model_name = model_name or _resolve_rerank_model()
    if model_name in _reranker_cache:
        return _reranker_cache[model_name]
    try:
        model = CrossEncoder(model_name)
        _reranker_cache[model_name] = model
        return model
    except Exception as e:
        logger.warning("重排序模型不可用 (%s): %s", model_name, e)
        _reranker_cache[model_name] = None
        return None


def _char_bigrams(text: str) -> set:
    cleaned = re.sub(r"\s+", "", text or "")
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)}


def _lexical_score(query: str, text: str) -> float:
    """字符二元组 Jaccard 相似度,作为无重排模型时的词面打分。"""
    q, t = _char_bigrams(query), _char_bigrams(text)
    if not q or not t:
        return 0.0
    inter = len(q & t)
    union = len(q | t)
    return inter / union if union else 0.0


def _rerank(query: str, candidates: List[Dict[str, Any]], top_k: int,
            rerank_model: Optional[str] = None) -> List[Dict[str, Any]]:
    if not candidates:
        return []

    model = _get_reranker(rerank_model or _resolve_rerank_model())
    scores = None
    if model is not None:
        pairs = [(query, c.get("text", "")) for c in candidates]
        try:
            scores = model.predict(pairs)
        except Exception as e:
            logger.warning("重排序失败，回退混合打分: %s", e)
            scores = None

    for i, c in enumerate(candidates):
        if scores is not None:
            c["rerank_score"] = round(float(scores[i]), 4)
        else:
            # 混合打分: 向量分 + 词面分
            c["rerank_score"] = round(0.7 * float(c.get("score", 0)) + 0.3 * _lexical_score(query, c.get("text", "")), 4)

    candidates.sort(key=lambda x: x["rerank_score"], reverse=True)
    return candidates[:top_k]


def retrieve_with_rerank(
    query: str,
    top_k: int = 5,
    initial_k: int = 20,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
    filter_metadata: Optional[Dict[str, Any]] = None,
    rerank_model: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """两阶段检索:先召回 initial_k, 再用 CrossEncoder/混合打分重排序取 top_k。"""
    candidates = retrieve(
        query, top_k=max(initial_k, top_k * 2), persist_dir=persist_dir,
        embed_model=embed_model, filter_metadata=filter_metadata,
    )
    if len(candidates) <= top_k:
        for c in candidates:
            c.setdefault("rerank_score", c.get("score", 0))
        return candidates
    ranked = _rerank(query, candidates, len(candidates), rerank_model=rerank_model)
    return _cover_comparison_subjects(query, ranked, top_k)


def _year_ok_for_historical(meta: Dict[str, Any], historical_question: bool,
                            requested_years: set) -> bool:
    """历史/年份查询时，判断块能否进入「命名主体优先」候选池。

    - 非历史查询：无年份约束，恒 True。
    - 泛历史查询（命中历史词但未指明具体年份）：不做年份收窄，恒 True。
    - 含具体年份且块未标注年份：排除，不能当作指定年份依据。
    - 含具体年份且块标注了其他年份：排除（明确不属于所问年份）。
    """
    if not historical_question or not requested_years:
        return True
    return bool(source_years(meta or {}) & requested_years)


def _cover_comparison_subjects(query, ranked, top_k, lexicon=None):
    groups = {}
    for item in ranked:
        meta = item.get('metadata') or {}
        if _matches_named_subject(query, meta, item.get('text', ''), lexicon):
            subject = _subject_name(meta, item.get('text', ''), lexicon) or meta.get('pest_disease', '')
            groups.setdefault(subject, []).append(item)
    if len(groups) < 2:
        return ranked[:top_k]
    # Reserve each explicitly named subject's substantive control paragraph.
    selected = []
    for items in groups.values():
        selected.append(next((item for item in items
                              if '防控措施' in (item.get('metadata') or {}).get('section', '')), items[0]))
    selected = selected[:top_k]
    for item in ranked:
        if len(selected) >= top_k:
            break
        if not any(item is existing for existing in selected):
            selected.append(item)
    return selected


def retrieve_with_details(
    query: str,
    top_k: int = 5,
    initial_k: int = 20,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
    filter_metadata: Optional[Dict[str, Any]] = None,
    rerank: bool = True,
) -> List[Dict[str, Any]]:
    """检索并返回可直接用于引用的结构化结果(含 id/title/source/text/score)。"""
    if rerank:
        docs = retrieve_with_rerank(
            query, top_k=top_k, initial_k=initial_k, persist_dir=persist_dir,
            embed_model=embed_model, filter_metadata=filter_metadata,
        )
    else:
        docs = retrieve(query, top_k=top_k, persist_dir=persist_dir,
                        embed_model=embed_model, filter_metadata=filter_metadata)

    results = []
    for i, d in enumerate(docs):
        meta = d.get("metadata", {}) or {}
        results.append({
            "index": i + 1,
            "id": meta.get("id") or meta.get("knowledge_id") or "",
            "title": meta.get("title") or meta.get("source") or "",
            "source": meta.get("source", ""),
            "type": meta.get("type", ""),
            "crop": meta.get("crop", ""),
            "source_url": meta.get("source_url", ""),
            "source_urls": meta.get("source_urls") or ([meta['source_url']] if meta.get('source_url') else []),
            "source_year": str(meta.get('source_year') or '') or next(iter(sorted(source_years(meta))), ''),
            "applicable_year": meta.get('applicable_year', ''),
            "published_date": meta.get('published_date', ''),
            "pest_disease": meta.get("pest_disease", ""),
            "text": d.get("text", ""),
            "score": round(float(d.get("score", 0)), 4),
            "rerank_score": d.get('rerank_score'),
        })
    return results


def retrieve_by_category(
    query: str,
    category: str,
    top_k: int = 5,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
) -> List[Dict[str, Any]]:
    """按分类检索"""
    return retrieve(query, top_k=top_k, persist_dir=persist_dir, embed_model=embed_model, filter_metadata={"type": category})


def retrieve_by_crop(
    query: str,
    crop: str,
    top_k: int = 5,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
) -> List[Dict[str, Any]]:
    """按作物检索"""
    return retrieve(query, top_k=top_k, persist_dir=persist_dir, embed_model=embed_model, filter_metadata={"crop": crop})


def search_similar_chunks(
    text: str,
    top_k: int = 5,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
) -> List[Dict[str, Any]]:
    """搜索相似文本块 (用于去重检测)"""
    return retrieve(text, top_k=top_k, persist_dir=persist_dir, embed_model=embed_model)
