"""Evaluate a fixed live index without generation or changing production settings."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'backend'))

from evaluation.repro import setup_determinism, environment_fingerprint
from evaluation.source_match import load_source_alias, source_key


def keyword_coverage(docs, keys, k):
    """Historical >=2-keyword heuristic on a single returned fragment; no page fallback."""
    def normalize(value):
        return re.sub(r'\s+', '', re.sub(r'<!--.*?-->|[*_`>#|\-]', '', value or '', flags=re.S))
    keys = [normalize(key) for key in keys if normalize(key)]
    return bool(keys) and any(sum(key in normalize(doc.get('text', '')) for key in keys) >= 2
                              for doc in docs[:k])


def metrics(docs, expected, keys, cutoffs):
    return {f'{kind}@{k}': (bool({source_key(doc.get('source', '')) for doc in docs[:k]} & expected)
                             if kind == 'hit' else keyword_coverage(docs, keys, k))
            for k in cutoffs for kind in ('hit', 'keyword')}


def review_category(raw, production, guard, expected_in_index):
    if guard:
        return 'evidence_policy_or_annotation_review'
    if not production['hit@1'] and production.get('hit@3'):
        return 'ranking_review'
    if production['hit@1'] and not production['keyword@1']:
        return 'fragment_or_answer_keys_review'
    if not expected_in_index:
        return 'corpus_or_source_annotation_review'
    if raw['keyword@5'] and not production.get('keyword@3'):
        return 'ranking_score_gate_or_visible_context_review'
    return 'retrieval_or_annotation_review'


def same_directory(left, right):
    return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    parser.add_argument('--qa-path', default=str(ROOT / 'datasets/text/qa/qa_natural.jsonl'))
    args = parser.parse_args()
    os.chdir(ROOT / 'backend')
    os.environ.setdefault('HF_HUB_OFFLINE', '1')
    determinism = setup_determinism(seed=42, num_threads=1)

    from app.config import settings
    from app.routers.chat import _rag_retrieve
    from app.services.rag.evidence import evidence_reply
    from app.services.rag.indexer import DEFAULT_PERSIST_DIR, EMBED_MODEL
    from app.services.rag.retriever import get_store, retrieve, _resolve_hybrid_enabled
    from app.services.rag.vector_store import active_directory

    if not settings.RAG_ENABLED:
        raise ValueError('RAG is disabled; cannot report a live retrieval baseline')
    store, _ = get_store(DEFAULT_PERSIST_DIR, EMBED_MODEL)
    generation = store.persist_dir
    load_source_alias(str(ROOT / 'agri-wiki/wiki/sources'))
    indexed_sources = {source_key(doc.get('metadata', {}).get('source', '')) for doc in store._docs}
    rows = [json.loads(line) for line in Path(args.qa_path).read_text(encoding='utf-8').splitlines() if line.strip()]
    if not rows or settings.RAG_TOP_K < 3:
        raise ValueError('Expected nonempty natural set and production top_k >=3')
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    checkpoint = out / 'rag_records.jsonl'
    checkpoint.write_text('', encoding='utf-8')
    # Warm up without counting cold model loading as steady-state retrieval latency.
    retrieve('水稻病虫害防治', top_k=5)
    records = []
    latencies = {'retrieval_top5': [], 'production_context': []}
    print(f'Index={generation}; chunks={store.count()}; questions={len(rows)}', flush=True)
    for number, row in enumerate(rows, 1):
        question = row.get('question', '').strip()
        sources = row.get('sources') or ([row['source']] if row.get('source') else [])
        if not question or not sources:
            raise ValueError(f'Invalid QA row {number}; denominator must not silently change')
        expected = {source_key(source) for source in sources}
        keys = row.get('answer_keys') or []
        start = time.perf_counter()
        raw = retrieve(question, top_k=5)
        latencies['retrieval_top5'].append((time.perf_counter() - start) * 1000)
        start = time.perf_counter()
        _, visible, _ = _rag_retrieve(question)
        latencies['production_context'].append((time.perf_counter() - start) * 1000)
        guard = evidence_reply(question, visible)
        raw_metrics = metrics(raw, expected, keys, (1, 3, 5))
        visible_metrics = metrics(visible, expected, keys, (1, 3))
        record = {'id': row.get('id'), 'question': question, 'type': row.get('type'),
                  'sources': sources, 'answer_keys': keys,
                  'retrieval_top5': {'metrics': raw_metrics, 'docs': raw},
                  'production_context': {'metrics': visible_metrics, 'docs': visible},
                  'pre_generation_abstention': guard,
                  'expected_source_in_index': bool(expected & indexed_sources)}
        if not visible_metrics['hit@1'] or not visible_metrics['keyword@1'] or guard:
            record['review_category'] = review_category(raw_metrics, visible_metrics, guard,
                                                       record['expected_source_in_index'])
        records.append(record)
        with checkpoint.open('a', encoding='utf-8') as output:
            output.write(json.dumps(record, ensure_ascii=False) + '\n')
        if number % 10 == 0:
            print(f'Evaluated {number}/{len(rows)}', flush=True)
    if not same_directory(active_directory(DEFAULT_PERSIST_DIR), generation):
        raise ValueError('Index changed during evaluation; discard mixed-generation results')
    n = len(records)
    profiles = {}
    for name in latencies:
        profile = {metric: round(sum(record[name]['metrics'][metric] for record in records) / n * 100, 2)
                   for metric in records[0][name]['metrics']}
        profile['mean_latency_ms'] = round(sum(latencies[name]) / n, 2)
        profiles[name] = profile
    summary = {'samples': n, 'index_generation': generation, 'index_chunks': store.count(),
               'embedding_model': EMBED_MODEL,
               'qa_sha256': hashlib.sha256(Path(args.qa_path).read_bytes()).hexdigest(),
               'profiles': profiles, 'hybrid_enabled': _resolve_hybrid_enabled(),
               'production_rerank': settings.RAG_RERANK, 'production_top_k': settings.RAG_TOP_K,
               'production_initial_k': settings.RAG_INITIAL_K,
               'production_min_cosine': settings.RAG_MIN_SCORE,
               'visible_chars': settings.LOCAL_CONTEXT_CHARS if settings.LOCAL_ONLY else None,
               'abstention_count': sum(bool(record['pre_generation_abstention']) for record in records),
               'review_categories': dict(Counter(record['review_category'] for record in records if 'review_category' in record)),
               'metric_note': 'keyword@k is >=2 answer-key matches in one fragment, not generated-answer accuracy or semantic grounding; no answers generated.',
               'determinism': determinism, 'environment': environment_fingerprint()}
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / 'rag_current_report.json').write_text(json.dumps({'summary': summary, 'records': records},
                                                          ensure_ascii=False, indent=2), encoding='utf-8')
    with (out / 'rag_review_queue.csv').open('w', encoding='utf-8-sig', newline='') as output:
        fields = ['id', 'question', 'type', 'review_category', 'expected_source_in_index',
                  'top1_source', 'hit@1', 'hit@3', 'keyword@1', 'keyword@3', 'pre_generation_abstention']
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for record in records:
            if 'review_category' not in record:
                continue
            docs = record['production_context']['docs']
            writer.writerow({**{key: record.get(key) for key in fields if key in record},
                             **record['production_context']['metrics'],
                             'top1_source': docs[0].get('source', '') if docs else ''})
    print('RAG_EVALUATION_COMPLETE ' + json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
