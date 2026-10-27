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
from typing import List, Dict, Any, Optional

import numpy as np

logger = logging.getLogger(__name__)

_EMBEDDING_FILENAME = "embeddings.npy"
_DOCS_FILENAME = "documents.jsonl"
_MODEL_FILENAME = "embedding_model.json"


def active_directory(persist_dir: str) -> str:
    """A single atomic pointer selects a fully validated generation."""
    pointer = os.path.join(persist_dir, 'current.json')
    if not os.path.exists(pointer):
        return persist_dir
    with open(pointer, encoding='utf-8') as f:
        generation = json.load(f)['generation']
    if os.path.basename(generation) != generation or generation in ('.', '..'):
        raise ValueError('Invalid vector generation')
    return os.path.join(persist_dir, 'generations', generation)


def _paths(persist_dir: str):
    return (
        os.path.join(persist_dir, _EMBEDDING_FILENAME),
        os.path.join(persist_dir, _DOCS_FILENAME),
        os.path.join(persist_dir, _MODEL_FILENAME),
    )


class LocalVectorStore:
    def __init__(self, persist_dir: str, embed_model: str):
        self.persist_dir = active_directory(persist_dir)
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

            # Verify model compatibility
            if os.path.exists(model_path):
                with open(model_path, encoding="utf-8") as f:
                    model_info = json.load(f)
                    if model_info.get("embed_model") != self.embed_model:
                        logger.warning(
                            "Embedding 模型不一致，旧索引可能无法正确检索。Stored: %s, Current: %s",
                            model_info.get("embed_model"), self.embed_model,
                        )

    def count(self) -> int:
        return len(self._docs)

    def add(self, ids: List[str], documents: List[str], metadatas: List[Dict], embeddings: List[List[float]]):
        with self._lock:
            emb = np.asarray(embeddings, dtype=np.float32)
            norms = np.linalg.norm(emb, axis=1, keepdims=True) + 1e-12
            emb = emb / norms

            if self._vectors is None or len(self._vectors) == 0:
                self._vectors = emb
            else:
                self._vectors = np.vstack([self._vectors, emb])

            vec_path, doc_path, model_path = _paths(self.persist_dir)

            with open(doc_path, "a", encoding="utf-8") as f:
                for i, did in enumerate(ids):
                    doc = {
                        "id": did,
                        "text": documents[i],
                        "metadata": metadatas[i] if metadatas else {},
                    }
                    self._docs.append(doc)
                    f.write(json.dumps(doc, ensure_ascii=False) + "\n")

            np.save(vec_path, self._vectors)
            with open(model_path, "w", encoding="utf-8") as f:
                json.dump({"embed_model": self.embed_model}, f)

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
        with self._lock:
            if not ids:
                return True

            id_set = set(ids)
            new_docs = [d for d in self._docs if d["id"] not in id_set]

            if len(new_docs) == len(self._docs):
                return False

            # Rebuild vectors
            if new_docs:
                # We need to recompute embeddings - for now just mark as needing rebuild
                logger.warning("Delete 需要重建向量，请改用 rebuild()；本次删除未生效。")
                return False

            self._docs = new_docs
            vec_path, doc_path, model_path = _paths(self.persist_dir)
            with open(doc_path, "w", encoding="utf-8") as f:
                for doc in self._docs:
                    f.write(json.dumps(doc, ensure_ascii=False) + "\n")
            return True

    def clear(self):
        with self._lock:
            self._docs = []
            self._vectors = None
            vec_path, doc_path, model_path = _paths(self.persist_dir)
            for p in [vec_path, doc_path, model_path]:
                if os.path.exists(p):
                    os.remove(p)

    def rebuild(self, embed_model_func):
        """Rebuild embeddings using provided embedding function"""
        with self._lock:
            if not self._docs:
                return

            texts = [d["text"] for d in self._docs]
            embeddings = embed_model_func(texts)
            self._vectors = np.asarray(embeddings, dtype=np.float32)

            vec_path, doc_path, model_path = _paths(self.persist_dir)
            np.save(vec_path, self._vectors)
            with open(model_path, "w", encoding="utf-8") as f:
                json.dump({"embed_model": self.embed_model}, f)
