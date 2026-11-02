"""知识库索引构建:将农业知识文档向量化并写入本地向量存储。"""
import json
import os
import re
import sys
import tempfile
import hashlib
from typing import List, Dict, Any, Optional
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")

try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    SentenceTransformer = None

from .vector_store import LocalVectorStore, writer_lock, publish_snapshot
from .text_cleaning import clean_retrieval_text
from .chunker import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    chunk_document,
)
from .chunker import split_paragraphs as _split_paragraphs_impl
from app.config import settings
from .embedding import get_embedding_model, fit_documents

_PROJECT_ROOT = str(os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 4)))
_SOURCE_ROOT = settings.RAG_SOURCE_ROOT or os.path.join(_PROJECT_ROOT, "agri-wiki")

# 读数端必须和写入端（ingest.py 用的是 settings.RAG_PERSIST_DIR）指向同一个目录，
# 否则「重建索引」写进去的文件，检索时读不到。
# 另外容器内本文件位于 /app/app/services/rag，上推 4 层会退化成 "/"，
# 直接拼接会得到不存在的 /backend/data/vector_store，所以显式配置优先。
_persist_dir = os.environ.get("RAG_PERSIST_DIR") or settings.RAG_PERSIST_DIR or "data/vector_store"
if not os.path.isabs(_persist_dir):
    # 相对路径按源码树解析，避免依赖进程 cwd
    _persist_dir = os.path.join(_PROJECT_ROOT, "backend", _persist_dir)
DEFAULT_PERSIST_DIR = _persist_dir

# 知识语料分两层（见 agri-wiki/AGENTS.md 的地盘划分）：
#   wiki/ —— 整理层：concepts 概念词条、entities 实体词条、sources 来源摘要页
#   raw/  —— 原始资料层：事实的唯一源头，摘要页是它的派生物
# 只索引 wiki/ 时，大量问答的依据原文（QA 测试集 714 个来源里 582 个只存在于
# raw/）根本不在索引里，检索必然落空，所以两层都要进索引。
DEFAULT_KNOWLEDGE_DIRS = [
    os.path.join(_SOURCE_ROOT, "wiki"),
    os.path.join(_SOURCE_ROOT, "raw"),
]
# 向后兼容：旧调用方（routers/knowledge.py）按单目录使用
DEFAULT_KNOWLEDGE_DIR = DEFAULT_KNOWLEDGE_DIRS[0]

# structured(json/jsonl) 只在整理层扫描。raw/ 下的 *.json 是爬虫脚本产物
# （search_api_*.json、catas_links.json…）、*.jsonl 是 SFT 训练语料，
# 混入会把噪声写进向量库。
DEFAULT_STRUCTURED_DIRS = [DEFAULT_KNOWLEDGE_DIRS[0]]

# raw/ 里混着爬虫脚本与站点导航页，不能当知识
_SKIP_DIRS = {"__pycache__", "training_data", "node_modules", ".git"}
_SKIP_FILES = {"readme.md", "log.md", "index.md", "agents.md"}

# 导航页/链接清单：raw/ 下被爬虫顺手存下来的栏目页（raw/专题.md、ippcaas_*.txt 等），
# 通篇是外链列表，进索引只会污染召回。按内容特征识别，不硬编码文件名。
_LINK_DUMP_RE = re.compile(r"(?:\]\(https?://|\s=>\s*https?://|^\s*https?://)")

# 是否在块首注入「《文档标题》｜章节」上下文。短块脱离标题后语义很弱，
# 注入后能显著提升召回；置 0 可关闭（用于对照实验）。
CHUNK_WITH_CONTEXT = os.environ.get("RAG_CHUNK_CONTEXT", "1").lower() not in ("0", "false", "no")

EMBED_MODEL = settings.RAG_EMBED_MODEL


def _looks_like_link_dump(text: str) -> bool:
    """短文本中绝大多数行都是外链 -> 判定为导航页。"""
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 3:
        return False
    linky = sum(1 for l in lines if _LINK_DUMP_RE.search(l))
    return linky / len(lines) > 0.6


def _read_text(fpath: Path) -> str:
    """按 UTF-8(含 BOM) → GBK 尝试解码。

    知识语料应为 UTF-8；raw/ 里混有 UTF-16 的爬虫调试转储，解码失败即视为
    非知识文件由调用方跳过，不让单个坏文件中断整次索引。
    """
    raw = fpath.read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("utf-8", raw, 0, 1, "unsupported encoding")


def _as_dirs(knowledge_dir) -> List[str]:
    """把 str / Path / 列表统一成目录列表。"""
    if isinstance(knowledge_dir, (list, tuple, set)):
        return [str(d) for d in knowledge_dir]
    return [str(knowledge_dir)]


def _relative_posix(fpath: Path, base: Path) -> str:
    try:
        return fpath.relative_to(base).as_posix()
    except ValueError:
        return fpath.name


def _infer_category(rel: str) -> str:
    low = rel.lower()
    if "disease" in low or "病害" in rel:
        return "disease"
    if "pest" in low or "虫害" in rel:
        return "pest"
    if "crop" in low or "作物" in rel:
        return "crop"
    if "treatment" in low or "防治" in rel:
        return "treatment"
    return "general"


def _split_paragraphs(text: str, max_len: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """兼容旧接口（ingest.py 仍在使用），实现委托给 chunker。"""
    return _split_paragraphs_impl(text, max_len=max_len, overlap=overlap)


def load_knowledge_docs(knowledge_dir) -> List[Dict[str, Any]]:
    """加载知识目录下的所有 Markdown/TXT 文档并分块。

    ``knowledge_dir`` 可以是单个目录，也可以是目录列表（如 [wiki, raw]）。
    """
    docs: List[Dict[str, Any]] = []
    source_root = Path(_SOURCE_ROOT)
    skipped: List[str] = []

    for dir_str in _as_dirs(knowledge_dir):
        knowledge_path = Path(dir_str)
        if not knowledge_path.exists():
            print(f"[indexer] Knowledge directory not found: {dir_str}")
            continue

        for ext in ("*.md", "*.txt"):
            for fpath in sorted(knowledge_path.rglob(ext)):
                if any(part in _SKIP_DIRS for part in fpath.parts):
                    continue
                if fpath.name.lower() in _SKIP_FILES:
                    continue
                try:
                    text = _read_text(fpath)
                    if not text.strip():
                        continue
                    if _looks_like_link_dump(text):
                        skipped.append(fpath.name)
                        continue
                    if "<!-- rag:exclude -->" in text:
                        continue

                    marker = re.search(r'<!-- knowledge-meta: (.*?) -->', text)
                    policy_meta = json.loads(marker.group(1)) if marker else {}
                    if not is_servable(policy_meta):
                        continue
                    title = next((line[2:].strip() for line in text.splitlines() if line.startswith('# ')), fpath.stem)
                    # Legacy curated pages also need temporal isolation.
                    history = policy_meta.get('policy') == 'historical' or bool(re.search(r'预报|预警|发生趋势|发生动态|虫情|周报|月报', title))
                    text = clean_retrieval_text(text)
                    # Source navigation belongs in the knowledge detail, not embedding text.
                    text = text.split('## 新增来源（各自适用范围见原文）')[0]

                    base = source_root if source_root in fpath.parents else knowledge_path
                    rel = _relative_posix(fpath, base)
                    category = _infer_category(rel)

                    for i, chunk in enumerate(chunk_document(text, title=title,
                                                            with_context=CHUNK_WITH_CONTEXT)):
                        docs.append({
                            "id": f"kb:{rel}:{i}",
                            "text": chunk["text"],
                            "metadata": {
                                "source": f"knowledge/{rel}",
                                "type": policy_meta.get('category', category),
                                "crop": policy_meta.get('crop', ''),
                                "pest_disease": policy_meta.get('pest_disease', ''),
                                "chunk_idx": i,
                                "file": rel,
                                "title": title,
                                "section": chunk.get("heading", ""),
                                "layer": "raw" if rel.startswith("raw/") else "wiki",
                                "historical_only": history,
                                "published_date": policy_meta.get('date', ''),
                                "source_url": policy_meta.get('url', ''),
                                "status": "published",
                                "source_year": policy_meta.get('source_year', ''),
                                "applicable_year": policy_meta.get('applicable_year', ''),
                            },
                        })
                except Exception as e:
                    skipped.append(f"{fpath.name}({type(e).__name__})")

    if skipped:
        print(f"[indexer] 跳过非知识文件 {len(skipped)} 个: {', '.join(skipped[:8])}"
              + (" ..." if len(skipped) > 8 else ""))

    return docs


def load_structured_knowledge(knowledge_dir) -> List[Dict[str, Any]]:
    """加载结构化知识 (JSON/JSONL)。接受单个目录或目录列表。"""
    docs = []
    for dir_str in _as_dirs(knowledge_dir):
        knowledge_path = Path(dir_str)
        if not knowledge_path.exists():
            continue
        for fpath in sorted(knowledge_path.rglob("*.json*")):
            if any(part in _SKIP_DIRS for part in fpath.parts):
                continue
            try:
                with open(fpath, encoding="utf-8") as f:
                    if fpath.suffix == ".jsonl":
                        for idx, line in enumerate(f):
                            if not line.strip():
                                continue
                            row = json.loads(line)
                            docs.append(process_structured_item(row, fpath, idx))
                    else:
                        data = json.load(f)
                        if isinstance(data, list):
                            for idx, item in enumerate(data):
                                docs.append(process_structured_item(item, fpath, idx))
                        elif isinstance(data, dict):
                            docs.append(process_structured_item(data, fpath, 0))
            except Exception as e:
                print(f"[indexer] Error loading structured {fpath}: {e}")

    return split_structured_docs(docs)


def process_structured_item(item: Dict, fpath: Path, idx: int) -> Dict[str, Any]:
    """处理结构化知识条目"""
    # 标准字段
    title = item.get("title", "")
    content = item.get("content", "")
    category = item.get("category", "general")
    crop = item.get("crop", "")
    pest_disease = item.get("pest_disease", "")
    source = item.get("source", "")

    # 构建文本
    text_parts = []
    if title:
        text_parts.append(f"标题: {title}")
    if crop:
        text_parts.append(f"作物: {crop}")
    if pest_disease:
        text_parts.append(f"病虫害: {pest_disease}")
    if content:
        text_parts.append(f"内容: {content}")

    text = "\n".join(text_parts)

    return {
        "id": f"structured:{fpath.resolve().as_posix()}:{idx}",
        "text": text,
        "metadata": {
            "source": f"structured/{fpath.name}",
            "type": category,
            "title": title,
            "crop": crop,
            "pest_disease": pest_disease,
            "original_source": source,
            "source_url": item.get('source_url', ''),
            "version": item.get('version', 1),
            "status": item.get('status', 'published'),
            "policy": item.get('policy', ''),
            "historical_only": item.get('policy') == 'historical',
            "source_year": item.get('source_year', ''),
            "applicable_year": item.get('applicable_year', ''),
            "published_date": item.get('published_date') or item.get('date', ''),
            "chunk_idx": idx,
        },
    }


def is_servable(meta):
    return meta.get('status', 'published') == 'published' and meta.get('policy') != 'archive'


def split_structured_docs(docs):
    result = []
    for doc in docs:
        if not is_servable(doc['metadata']):
            continue
        for i, text in enumerate(_split_paragraphs(doc['text'])):
            result.append({**doc, 'id': f"{doc['id']}:chunk:{i}", 'text': text,
                           'metadata': {**doc['metadata'], 'chunk_idx': i}})
    return result


def knowledge_documents(item):
    if item.status != 'published':
        return []
    return [{'id': f'kb:{item.id}:{i}', 'text': text, 'metadata': {
        'knowledge_id': item.id, 'source': item.source or f'database/{item.id}',
        'type': item.category, 'title': item.title, 'crop': item.crop or '',
        'pest_disease': item.pest_disease or '', 'source_url': item.source_url or '',
        'historical_only': bool(re.search(r'预报|预警|发生趋势|发生动态|虫情|周报|月报', item.title or '')),
        'status': item.status, 'version': item.version, 'chunk_idx': i}}
        for i, text in enumerate(_split_paragraphs(item.content or ''))]


def load_database_knowledge(db=None) -> List[Dict[str, Any]]:
    """Rebuild from current published rows, never from stale vector snapshots."""
    if db is None:
        from app.database import SessionLocal
        with SessionLocal() as session:
            return load_database_knowledge(session)
    from app.models.db_models import Knowledge
    docs = []
    for item in db.query(Knowledge).filter(Knowledge.status == 'published').order_by(Knowledge.id).yield_per(100):
        docs.extend(knowledge_documents(item))
    return docs


def build_index(
    knowledge_dir=DEFAULT_KNOWLEDGE_DIRS,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
    force_rebuild: bool = False,
    structured_dirs=DEFAULT_STRUCTURED_DIRS,
    database_docs: Optional[List[Dict[str, Any]]] = None,
) -> int:
    # All entry points publish a full replacement; ID skipping cannot handle deletion.
    def source_signature():
        files = []
        for directory in _as_dirs(knowledge_dir) + _as_dirs(structured_dirs):
            for path in sorted(Path(directory).rglob('*')):
                if path.resolve().is_relative_to(Path(persist_dir).resolve()):
                    continue
                if path.is_file() and path.suffix.lower() in ('.md', '.txt', '.json', '.jsonl'):
                    files.append((str(path), hashlib.sha256(path.read_bytes()).hexdigest()))
        return files

    with writer_lock(persist_dir):
        for directory in _as_dirs(knowledge_dir) + _as_dirs(structured_dirs):
            if not Path(directory).is_dir():
                raise ValueError(f'必需语料目录不可用，已保留原索引: {directory}')
        supplied = database_docs is not None
        source_snapshot = source_signature()
        snapshot = database_docs if supplied else load_database_knowledge()
        root = Path(persist_dir).resolve()
        with tempfile.TemporaryDirectory(prefix='.build-', dir=root) as staging:
            count = _build_index(knowledge_dir, staging, embed_model, False, structured_dirs, snapshot)
            if not count:
                raise ValueError('没有可发布的知识，已保留原索引')
            store = LocalVectorStore(staging, embed_model)
            if not supplied and snapshot != load_database_knowledge():
                raise ValueError('构建期间知识已变化，请重试；已保留原索引')
            if source_snapshot != source_signature():
                raise ValueError('构建期间语料已变化，请重试；已保留原索引')
            publish_snapshot(root, store._docs, store._vectors, embed_model)
        return count


def _build_index(
    knowledge_dir=DEFAULT_KNOWLEDGE_DIRS,
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
    force_rebuild: bool = False,
    structured_dirs=DEFAULT_STRUCTURED_DIRS,
    database_docs=None,
) -> int:
    """构建向量索引。

    ``knowledge_dir`` / ``structured_dirs`` 均接受单个目录或目录列表。
    """
    if SentenceTransformer is None:
        raise ImportError("sentence-transformers not installed. Run: pip install sentence-transformers")

    print(f"[indexer] 加载 embedding 模型 {embed_model} ...")
    model = get_embedding_model(embed_model, SentenceTransformer)
    model.max_seq_length = 512

    print("[indexer] 加载非结构化知识文档 ...")
    wiki_docs = load_knowledge_docs(knowledge_dir)
    print(f"  文档块: {len(wiki_docs)}")

    print("[indexer] 加载结构化知识 ...")
    structured_docs = load_structured_knowledge(structured_dirs)
    print(f"  结构化块: {len(structured_docs)}")

    all_docs = list(database_docs or []) + wiki_docs + structured_docs
    if not all_docs:
        print("[indexer] 无文档可索引,退出")
        return 0

    # 同一段文字可能同时出现在 raw 原文与其 wiki 摘要页里，保留先出现的
    # （raw 排在 wiki 之后，故优先保留整理层），避免重复块挤占 top-k。
    seen_text = set()
    deduped = []
    for d in all_docs:
        key = re.sub(r"\s+", "", d["text"])
        if key in seen_text and not d.get('metadata', {}).get('knowledge_id'):
            continue
        seen_text.add(key)
        deduped.append(d)
    if len(deduped) != len(all_docs):
        print(f"[indexer] 去重: {len(all_docs)} -> {len(deduped)} 块")
    all_docs = fit_documents(deduped, model)

    store = LocalVectorStore(persist_dir, embed_model)
    print(f"[indexer] 初始化向量存储: {persist_dir} (已有 {store.count()} 条)")

    if force_rebuild:
        store.clear()
        print("[indexer] 强制重建模式: 清空现有索引")

    # 只处理新文档
    existing_ids = {d["id"] for d in store._docs}
    new_docs = [d for d in all_docs if d["id"] not in existing_ids]

    if not new_docs:
        print("[indexer] 无新文档需要索引")
        return store.count()

    texts = [d["text"] for d in new_docs]
    print(f"[indexer] 向量化 {len(texts)} 个新文档块 ...")
    embeddings = model.encode(texts, batch_size=64, show_progress_bar=True,
                              normalize_embeddings=True, convert_to_numpy=True)

    print("[indexer] 写入向量存储 ...")
    store.add(
        ids=[d["id"] for d in new_docs],
        documents=texts,
        metadatas=[d["metadata"] for d in new_docs],
        embeddings=embeddings,
    )

    print(f"[indexer] 完成. 向量存储共 {store.count()} 条记录.")
    return store.count()


def add_documents(
    documents: List[Dict[str, Any]],
    persist_dir: str = DEFAULT_PERSIST_DIR,
    embed_model: str = EMBED_MODEL,
) -> int:
    """Replace every supplied source's chunks in an isolated generation.

    Deleting a source requires full build_index, which always replaces the corpus.
    """
    if not documents:
        return 0
    if SentenceTransformer is None:
        raise ImportError('sentence-transformers not installed')
    model = get_embedding_model(embed_model, SentenceTransformer)
    documents = fit_documents(documents, model)
    with writer_lock(persist_dir):
        store = LocalVectorStore(persist_dir, embed_model)
        def source(doc):
            meta = doc.get('metadata') or {}
            return meta.get('knowledge_id') or meta.get('source') or doc['id']
        sources = {source(doc) for doc in documents}
        keep = [i for i, doc in enumerate(store._docs) if source(doc) not in sources]
        texts = [d['text'] for d in documents]
        import numpy as np
        embeddings = model.encode(texts, batch_size=64, normalize_embeddings=True, convert_to_numpy=True)
        embeddings = np.asarray(embeddings, dtype=np.float32)
        embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True) + 1e-12
        docs = [store._docs[i] for i in keep] + documents
        vectors = np.vstack([store._vectors[keep], embeddings]) if keep else embeddings
        publish_snapshot(persist_dir, docs, vectors, embed_model)
        return len(docs)


def remove_database_knowledge_index(knowledge_id, persist_dir: str = DEFAULT_PERSIST_DIR,
                                    embed_model: str = EMBED_MODEL) -> int:
    """从在线索引中原子移除某个数据库知识条目的全部块（删除 / 撤稿场景）。

    只重新发布一代「不含该条目」的索引，其余块的向量沿用现有快照，不必全量重建。
    返回移除的块数；条目本不在索引中则返回 0。
    """
    if not knowledge_id:
        return 0
    store = LocalVectorStore(persist_dir, embed_model)
    prefix = f'kb:{knowledge_id}:'
    ids = [d['id'] for d in store._docs
           if (d.get('metadata') or {}).get('knowledge_id') == knowledge_id
           or str(d.get('id', '')).startswith(prefix)]
    if not ids:
        return 0
    store.delete(ids)
    return len(ids)


def sync_database_knowledge_index(item, persist_dir: str = DEFAULT_PERSIST_DIR,
                                  embed_model: str = EMBED_MODEL) -> dict:
    """把单条数据库知识同步进在线索引，保持「发布即可检索、撤稿即失效」。

    - 已发布且内容非空：按 knowledge_id 整组替换其块（复用 add_documents 的原子语义，
      只重新嵌入该条目，其余向量沿用现有快照）。
    - 草稿 / 归档 / 内容被清空：移除其块，避免问答继续命中已失效内容。
    """
    docs = knowledge_documents(item) if item is not None else []
    if docs:
        add_documents(docs, persist_dir=persist_dir, embed_model=embed_model)
        return {'action': 'upsert', 'chunks': len(docs)}
    removed = remove_database_knowledge_index(
        getattr(item, 'id', None), persist_dir=persist_dir, embed_model=embed_model)
    return {'action': 'remove', 'chunks': removed}


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="构建农业知识库向量索引")
    ap.add_argument("--knowledge-dir", default=",".join(DEFAULT_KNOWLEDGE_DIRS),
                    help="知识目录，多个用逗号分隔")
    ap.add_argument("--structured-dir", default=",".join(DEFAULT_STRUCTURED_DIRS),
                    help="结构化知识目录，多个用逗号分隔")
    ap.add_argument("--persist-dir", default=DEFAULT_PERSIST_DIR)
    ap.add_argument("--embed-model", default=EMBED_MODEL)
    ap.add_argument("--force-rebuild", action="store_true", help="强制重建索引")
    args = ap.parse_args()

    def _dirs(raw: str):
        items = [p.strip() for p in raw.split(",") if p.strip()]
        return items[0] if len(items) == 1 else items

    count = build_index(
        knowledge_dir=_dirs(args.knowledge_dir),
        persist_dir=args.persist_dir,
        embed_model=args.embed_model,
        force_rebuild=args.force_rebuild,
        structured_dirs=_dirs(args.structured_dir),
    )
    sys.exit(0 if count else 1)
