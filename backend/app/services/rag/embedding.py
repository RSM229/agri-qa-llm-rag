"""Shared, bounded embedding model cache and final tokenizer-aware splitting."""
from functools import lru_cache
from threading import RLock

_lock = RLock()


@lru_cache(maxsize=2)
def _load(name, factory):
    model = factory(name)
    model.max_seq_length = 512
    return model


def get_embedding_model(name, factory):
    with _lock:
        return _load(name, factory)


def fit_documents(docs, model):
    """Split final text without truncation, including headings and special tokens."""
    tokenizer = getattr(model, 'tokenizer', None)
    if tokenizer is None:
        return docs  # Lightweight test embedders need not implement a tokenizer.
    limit = model.max_seq_length
    fitted = []
    for doc in docs:
        remaining = doc['text']
        parts = []
        while remaining:
            lo, hi = 1, len(remaining)
            if len(tokenizer.encode(remaining[:1], add_special_tokens=True)) > limit:
                raise ValueError('Tokenizer budget cannot fit one character')
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if len(tokenizer.encode(remaining[:mid], add_special_tokens=True)) <= limit:
                    lo = mid
                else:
                    hi = mid - 1
            parts.append(remaining[:lo])
            remaining = remaining[lo:]
        for i, text in enumerate(parts):
            fitted.append({**doc, 'id': doc['id'] if len(parts) == 1 else f"{doc['id']}:token:{i}",
                           'text': text, 'metadata': {**doc['metadata'], 'token_part': i}})
    return fitted
