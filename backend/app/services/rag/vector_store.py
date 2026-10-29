"""轻量向量存储:纯 numpy 余弦检索,避免 Rust HNSW 在 Windows/CPU 上的不稳定。

格式:
  persist_dir/
    embedding_model.json      # 记录 embedding 模型名
    documents.jsonl           # 每行 {id, text, metadata}
    embeddings.npy            # (N, D) float32 归一化向量
"""
import json
import logging
import os
import threading
import uuid
from pathlib import Path
from filelock import FileLock
from typing import List, Dict, Any, Optional

import numpy as np

logger = logging.getLogger(__name__)

_EMBEDDING_FILENAME = "embeddings.npy"
_DOCS_FILENAME = "documents.jsonl"
_MODEL_FILENAME = "embedding_model.json"


def writer_lock(persist_dir):
    root = Path(persist_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return FileLock(str(root / '.writer.lock'), timeout=120)


def publish_snapshot(persist_dir, docs, vectors, embed_model):
    """Caller holds writer_lock; readers only see immutable complete generations."""
    root = Path(persist_dir)
    vectors = np.asarray(vectors, dtype=np.float32)
    if (vectors.ndim != 2 or len(docs) != len(vectors)
            or (docs and vectors.shape[1] == 0)
            or not np.isfinite(vectors).all()
            or len({d['id'] for d in docs}) != len(docs)):
        raise ValueError('Invalid vector snapshot')
    generation = 'knowledge-' + uuid.uuid4().hex
    target = root / 'generations' / generation
    target.mkdir(parents=True)
    np.save(target / _EMBEDDING_FILENAME, vectors)
    with (target / _DOCS_FILENAME).open('w', encoding='utf-8') as output:
        for doc in docs:
            output.write(json.dumps(doc, ensure_ascii=False) + '\n')
    (target / _MODEL_FILENAME).write_text(json.dumps({'embed_model': embed_model}), encoding='utf-8')
    pointer = root / ('.current-' + uuid.uuid4().hex + '.json')
    try:
        with pointer.open('w', encoding='utf-8') as output:
            json.dump({'generation': generation}, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(pointer, root / 'current.json')
    finally:
        pointer.unlink(missing_ok=True)


def active_directory(persist_dir: str) -> str:
    """A single atomic pointer selects a fully validated generation."""
    pointer = os.path.join(persist_dir, 'current.json')
    if not os.path.exists(pointer):
        return persist_dir
    with open(pointer, encoding='utf-8') as f:
        generation = json.load(f)['generation']
    if os.path.basename(generation) != generation or generation in ('.', '..'):
        raise ValueError('Invalid vector generation')
    target = os.path.join(persist_dir, 'generations', generation)
    if not os.path.isdir(target):
        raise ValueError('Vector generation is missing; rebuild required')
    return target


def _paths(persist_dir: str):
    return (
        os.path.join(persist_dir, _EMBEDDING_FILENAME),
        os.path.join(persist_dir, _DOCS_FILENAME),
        os.path.join(persist_dir, _MODEL_FILENAME),
    )


class LocalVectorStore:
    def __init__(self, persist_dir: str, embed_model: str):
        self.root_dir = str(Path(persist_dir).resolve())
        self.persist_dir = active_directory(self.root_dir)
        self.embed_model = embed_model
        self._lock = threading.RLock()
        os.makedirs(persist_dir, exist_ok=True)
        self._vectors: Optional[np.ndarray] = None
        self._docs: List[Dict[str, Any]] = []
        self.load()

    def load(self):
        with self._lock:
            vec_path, doc_path, model_path = _paths(self.persist_dir)
            if os.path.exists(doc_path):
                with open(doc_path, encoding="utf-8") as f:
                    self._docs = [json.loads(l) for l in f if l.strip()]
            if os.path.exists(vec_path):
                self._vectors = np.load(vec_path)

            self.disk_signature = self.current_disk_signature()
            # Verify model compatibility
            if os.path.exists(model_path):
                with open(model_path, encoding="utf-8") as f:
                    model_info = json.load(f)
                    if model_info.get("embed_model") != self.embed_model:
                        raise ValueError('Embedding 模型不一致，请重建索引: '
                                         f"{model_info.get('embed_model')} != {self.embed_model}")
            elif self._docs:
                raise ValueError('索引缺少模型标识，请重建索引')
            if self._docs and (self._vectors is None or self._vectors.ndim != 2
                               or len(self._vectors) != len(self._docs)
                               or self._vectors.shape[1] == 0
                               or len({d['id'] for d in self._docs}) != len(self._docs)
                               or not np.isfinite(self._vectors).all()):
                raise ValueError('Invalid vector store; rebuild required')

    def current_disk_signature(self):
        signature = []
        for path in _paths(self.persist_dir):
            try:
                stat = os.stat(path)
                signature.append((stat.st_mtime_ns, stat.st_size))
            except FileNotFoundError:
                signature.append(None)
        return tuple(signature)

    def count(self) -> int:
        return len(self._docs)

    def add(self, ids: List[str], documents: List[str], metadatas: List[Dict], embeddings: List[List[float]]):
        with self._lock, writer_lock(self.root_dir):
            self.persist_dir = active_directory(self.root_dir)
            self._docs, self._vectors = [], None
            self.load()
            emb = np.asarray(embeddings, dtype=np.float32)
            if (emb.ndim != 2 or len(ids) != len(documents) or len(ids) != len(emb)
                    or (metadatas and len(metadatas) != len(ids))
                    or not np.isfinite(emb).all() or len(set(ids)) != len(ids)):
                raise ValueError('Invalid embeddings/documents')
            if not ids:
                return
            if self._vectors is not None and len(self._vectors) and self._vectors.shape[1] != emb.shape[1]:
                raise ValueError('Embedding dimension mismatch; rebuild required')
            emb = emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-12)
            # Upsert IDs, preserving alignment; writers reload under a shared lock.
            id_set = set(ids)
            retained = [i for i, doc in enumerate(self._docs) if doc['id'] not in id_set]
            docs = [self._docs[i] for i in retained] + [
                {'id': did, 'text': documents[i], 'metadata': metadatas[i] if metadatas else {}}
                for i, did in enumerate(ids)]
            vectors = np.vstack([self._vectors[retained], emb]) if retained else emb
            publish_snapshot(self.root_dir, docs, vectors, self.embed_model)
            self.persist_dir = active_directory(self.root_dir)
            self._docs, self._vectors = [], None
            self.load()

    def query(self, query_embedding: np.ndarray, top_k: int = 5, allow_historical: bool = True) -> List[Dict[str, Any]]:
        with self._lock:
            if len(self._docs) == 0 or self._vectors is None:
                return []

            q = np.asarray(query_embedding, dtype=np.float32).reshape(-1)
            q = q / (np.linalg.norm(q) + 1e-12)

            sims = self._vectors @ q
            k = min(top_k, len(self._docs))
            ranked = np.argsort(-sims)
            idx = [i for i in ranked if allow_historical or not self._docs[i].get('metadata', {}).get('historical_only')][:k]

            out = []
            for i in idx:
                doc = self._docs[i]
                out.append({
                    "idx": int(i),
                    "text": doc["text"],
                    "metadata": doc["metadata"],
                    "score": round(float(sims[i]), 4),
                })
            return out

    def delete(self, ids: List[str]) -> bool:
        with self._lock, writer_lock(self.root_dir):
            if not ids:
                return True
            latest = LocalVectorStore(self.root_dir, self.embed_model)
            id_set = set(ids)
            retained = [i for i, doc in enumerate(latest._docs) if doc['id'] not in id_set]
            if len(retained) == latest.count():
                return False
            publish_snapshot(self.root_dir, [latest._docs[i] for i in retained],
                             latest._vectors[retained], self.embed_model)
            self.persist_dir = active_directory(self.root_dir)
            self._docs, self._vectors = [], None
            self.load()
            return True

    def clear(self):
        with self._lock, writer_lock(self.root_dir):
            dim = self._vectors.shape[1] if self._vectors is not None else 0
            publish_snapshot(self.root_dir, [], np.empty((0, dim)), self.embed_model)
            self.persist_dir = active_directory(self.root_dir)
            self._docs, self._vectors = [], None
            self.load()

    def rebuild(self, embed_model_func):
        with self._lock, writer_lock(self.root_dir):
            latest = LocalVectorStore(self.root_dir, self.embed_model)
            if not latest._docs:
                return
            vectors = embed_model_func([d['text'] for d in latest._docs])
            publish_snapshot(self.root_dir, latest._docs, vectors, self.embed_model)
            self.persist_dir = active_directory(self.root_dir)
            self._docs, self._vectors = [], None
            self.load()
