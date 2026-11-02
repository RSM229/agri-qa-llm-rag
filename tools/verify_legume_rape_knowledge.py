"""Validate a manifest batch's public APIs, prompts and bee-safety answer."""
import json
import sys
import time
from pathlib import Path
import requests

sys.path.insert(0, '/app')
from app.routers.chat import _rag_retrieve
from app.services.ai.manager import get_provider
from app.services.rag.references import format_references

ROOT = Path('/tmp/other-crops-20261013')
manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
report = {'public_api': [], 'retrieval': []}

def save():
    (ROOT / 'live-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

for item in manifest:
    response = requests.get('http://127.0.0.1:8000/api/knowledge', params={
        'keyword': item['title'], 'crop': item['crop'], 'category': item['category'], 'limit': 100}, timeout=30)
    response.raise_for_status()
    rows = [row for row in response.json() if row['title'] == item['title']]
    assert len(rows) == 1, item['title']
    detail = requests.get('http://127.0.0.1:8000/api/knowledge/' + rows[0]['id'], timeout=30)
    detail.raise_for_status()
    assert detail.json()['source_url'] == item['source_url']
    assert '注意事项' in detail.json()['content']
    report['public_api'].append({'title': item['title'], 'passed': True})
print('14 public list/detail checks passed', flush=True)
save()
for item in manifest:
    query = item['title'] + '什么时候防控，需注意什么？'
    prompt, docs, citations = _rag_retrieve(query, crop=item['crop'])
    checks = {value: bool(prompt and value in prompt) for value in item['expected_conditions']}
    report['retrieval'].append({'title': item['title'], 'checks': checks, 'docs': docs, 'prompt': prompt})
    save()
    print(json.dumps({'title': item['title'], 'checks': checks}, ensure_ascii=False), flush=True)
query = '依据2026年冬油菜春季方案，油菜菌核病花期什么时候防治，如何保护蜜蜂？只回答原文支持的条件和注意事项。'
prompt, docs, citations = _rag_retrieve(query, crop='油菜')
assert prompt and '80%' in prompt and '蜜蜂' in prompt
started = time.monotonic()
answer = get_provider('local').chat([{'role': 'user', 'content': query}], system_prompt=prompt, temperature=0.1)
answer = format_references(answer, citations)
report['generated_answer'] = {'query': query, 'seconds': round(time.monotonic()-started, 2),
                            'answer': answer, 'docs': docs, 'citations': citations}
save()
print('Flower-period answer generated', flush=True)
assert all(all(row['checks'].values()) for row in report['retrieval']), 'Missing conditions from actual prompts'
