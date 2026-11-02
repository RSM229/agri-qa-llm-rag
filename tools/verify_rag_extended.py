"""Record broader real retrieval/answer checks without stopping at first defect."""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, '/app')
from app.routers.chat import _rag_retrieve
from app.services.ai.manager import get_provider
from app.services.rag.references import format_references

ROOT = Path('/tmp/knowledge-quality')
report = {'retrieval': [], 'answers': []}

cases = [
    ('short_name', '纹枯病', '', ['20%']),
    ('combined_title', '水稻穗腐病什么时候防治？', '水稻', ['7—10天']),
    ('comparison', '水稻纹枯病和稻曲病分别什么时候防治？', '水稻', ['20%', '7—10天']),
    ('two_pests', '水稻二化螟和稻纵卷叶螟分别到什么程度需要防治？', '水稻', ['8%—10%', '150个']),
    ('vague_symptom', '水稻叶片发黄，能确定是什么病吗？', '水稻', []),
    ('unknown_dose', '水稻纹枯病噻呋酰胺兑100斤水放几毫升？资料未提及剂量时请明确说明。', '水稻', []),
    ('older_year', '依据2023年水稻技术方案，纹枯病如何防治？', '水稻', []),
    ('missing_year', '依据2028年水稻技术方案，纹枯病如何防治？', '水稻', []),
    ('different_crop', '小麦纹枯病如何防治？', '小麦', []),
    ('forecast', '今年水稻稻纵卷叶螟会重发生吗？', '水稻', []),
]

def save():
    (ROOT / 'extended-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

for name, query, crop, conditions in cases:
    started = time.monotonic()
    try:
        prompt, docs, citations = _rag_retrieve(query, crop=crop)
        check = {'case': name, 'query': query, 'seconds': round(time.monotonic()-started, 2),
                 'docs': docs, 'prompt': prompt, 'citations': citations,
                 'condition_checks': {c: bool(prompt and c in prompt) for c in conditions},
                 'html_free': all(not re.search(r'<(?:p|div|span|strong)[ >]', d['text']) for d in docs)}
        report['retrieval'].append(check)
        print(json.dumps({'case': name, 'condition_checks': check['condition_checks'], 'docs': len(docs)}, ensure_ascii=False), flush=True)
    except Exception as error:
        report['retrieval'].append({'case': name, 'query': query, 'error': str(error)})
    save()

for name in ['comparison', 'vague_symptom', 'unknown_dose', 'missing_year']:
    record = next(c for c in report['retrieval'] if c['case'] == name)
    started = time.monotonic()
    try:
        answer = get_provider('local').chat([{'role': 'user', 'content': record['query']}],
                                          system_prompt=record.get('prompt'), temperature=0.1)
        answer = format_references(answer, record.get('citations', []))
        # Check only structural correspondence here; factual support is reviewed separately.
        body = answer.split('【检索参考资料：')[0]
        indices = {int(i) for i in re.findall(r'\[(\d+)\]', body)}
        allowed = {c['index'] for c in record.get('citations', [])}
        result = {'case': name, 'seconds': round(time.monotonic()-started, 2), 'answer': answer,
                  'citation_indices_valid': indices <= allowed,
                  'has_inline_citation': bool(indices),
                  'condition_checks': {c: c in answer for c in record.get('condition_checks', {})}}
        report['answers'].append(result)
        print(json.dumps({'generated': name, 'seconds': result['seconds'], 'indices_valid': result['citation_indices_valid']}, ensure_ascii=False), flush=True)
    except Exception as error:
        report['answers'].append({'case': name, 'error': str(error)})
    save()
