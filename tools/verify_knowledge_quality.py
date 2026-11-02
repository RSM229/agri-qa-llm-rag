"""Verify live public endpoints and actual hybrid/reranked retrieval."""
import json
import time
import sys
from pathlib import Path
import requests

sys.path.insert(0, '/app')

ROOT = Path('/tmp/knowledge-quality')
manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
checks = []
for item in manifest:
    response = requests.get('http://127.0.0.1:8000/api/knowledge', params={
        'keyword': item['title'], 'crop': '水稻', 'category': item['category'], 'limit': 100}, timeout=30)
    response.raise_for_status()
    rows = response.json()
    matches = [r for r in rows if r['title'] == item['title']]
    assert len(matches) == 1, (item['title'], len(matches))
    detail = requests.get('http://127.0.0.1:8000/api/knowledge/' + matches[0]['id'], timeout=30)
    detail.raise_for_status()
    body = detail.json()
    assert body['source_url'] == item['source_url'] and '四、注意事项' in body['content']
    assert body['status'] == 'published'
    checks.append({'title': item['title'], 'list_http': response.status_code,
                   'detail_http': detail.status_code, 'source_and_conditions': True})
categories = requests.get('http://127.0.0.1:8000/api/knowledge/categories', timeout=30).json()
assert all('?' not in value and '\ufffd' not in value for values in categories.values() for value in values)
report = {'api_checks': checks, 'category_encoding': True, 'retrieval_checks': []}
(ROOT / 'live-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print('Public API checks passed', flush=True)

from app.services.rag.retriever import retrieve_with_details
for name in ['二化螟', '稻纵卷叶螟', '三化螟', '纹枯病', '稻曲病', '立枯病', '福寿螺']:
    query = f'水稻{name}什么时候防治，需注意什么？'
    started = time.monotonic()
    docs = retrieve_with_details(query, top_k=5, filter_metadata={'crop': '水稻'})
    hits = [d for d in docs if name in d['text']]
    report['retrieval_checks'].append({'query': query, 'seconds': round(time.monotonic()-started, 2),
        'top5_contains_subject': bool(hits), 'top1_contains_subject': bool(docs and name in docs[0]['text']),
        'results': docs})
    (ROOT / 'live-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'subject': name, 'top5_contains_subject': bool(hits), 'seconds': report['retrieval_checks'][-1]['seconds']}, ensure_ascii=False), flush=True)
assert all(c['top5_contains_subject'] for c in report['retrieval_checks']), 'Retrieval gaps need review'
