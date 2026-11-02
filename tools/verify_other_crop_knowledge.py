"""Check new public cards and real cross-crop chat retrieval against local excerpts."""
import json
import sys
import time
from pathlib import Path
import requests

sys.path.insert(0, '/app')
from app.routers.chat import _rag_retrieve
from app.services.ai.manager import get_provider
from app.services.rag.references import format_references

root = Path('/tmp/other-crops')
manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
report = {'public_api': [], 'retrieval': []}
for item in manifest:
    response = requests.get('http://127.0.0.1:8000/api/knowledge', params={
        'keyword': item['title'], 'crop': item['crop'], 'category': item['category'], 'limit': 100}, timeout=30)
    response.raise_for_status()
    matches = [row for row in response.json() if row['title'] == item['title']]
    assert len(matches) == 1, item['title']
    detail = requests.get('http://127.0.0.1:8000/api/knowledge/' + matches[0]['id'], timeout=30)
    detail.raise_for_status()
    assert detail.json()['source_url'] == item['source_url']
    report['public_api'].append({'title': item['title'], 'crop': item['crop'], 'passed': True})
print('20 public list/detail checks passed', flush=True)

expected = {
    '小麦条锈病': ['0.5%—1%'], '小麦赤霉病': ['齐穗至扬花初期'],
    '小麦白粉病': ['10%'], '小麦纹枯病': ['10%'], '小麦茎基腐病': ['5%'], '小麦蚜虫': ['200头', '500'],
    '玉米螟': ['放蜂前后10天'], '玉米大斑病': ['7—10天'], '玉米小斑病': ['7—10天'], '玉米茎腐病': ['种子处理剂'],
    '马铃薯晚疫病': ['7—10天'], '马铃薯早疫病': ['苯甲·丙环唑'],
    '马铃薯疮痂病': ['解淀粉芽孢杆菌'], '马铃薯块茎蛾': ['二龄幼虫分散前'],
}
for title, conditions in expected.items():
    item = next(row for row in manifest if row['title'] == title)
    query = f'{title}什么时候防控，需注意什么？'
    prompt, docs, citations = _rag_retrieve(query, crop=item['crop'])
    checks = {value: bool(prompt and value in prompt) for value in conditions}
    report['retrieval'].append({'title': title, 'checks': checks, 'docs': docs, 'prompt': prompt})
    (root / 'live-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'title': title, 'checks': checks}, ensure_ascii=False), flush=True)
query = '依据2026年方案，小麦纹枯病和水稻纹枯病分别到什么程度防治？请保留作物、指标和时期。'
prompt, docs, citations = _rag_retrieve(query)
assert prompt and '10%' in prompt and '20%' in prompt
report['cross_crop_retrieval'] = {'query': query, 'docs': docs, 'prompt': prompt}
started = time.monotonic()
answer = get_provider('local').chat([{'role': 'user', 'content': query}], system_prompt=prompt, temperature=0.1)
answer = format_references(answer, citations)
report['cross_crop_answer'] = {'seconds': round(time.monotonic()-started, 2), 'answer': answer, 'citations': citations}
(root / 'live-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print('Cross-crop answer generated', flush=True)
assert all(all(row['checks'].values()) for row in report['retrieval']), 'Some conditions missing from actual local prompt'
