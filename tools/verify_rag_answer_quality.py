"""Verify the actual chat retrieval/prompt chain, then one local generated answer."""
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
cases = [('二化螟', '8%—10%'), ('稻纵卷叶螟', '150个'), ('三化螟', '40块'),
         ('纹枯病', '20%'), ('稻曲病', '7—10天'), ('立枯病', '出现症状'), ('福寿螺', '1—2头/平方米')]
checks = []
for name, condition in cases:
    query = f'水稻{name}什么时候防治，需注意什么？'
    started = time.monotonic()
    prompt, docs, citations = _rag_retrieve(query)
    assert prompt and docs and citations, query
    assert any(condition in d['text'] for d in docs), (query, 'condition missing from actual chat top3')
    assert condition in prompt, (query, 'condition lost from local prompt')
    assert all(not re.search(r'<(?:p|strong|span|div)[ >]', d['text']) for d in docs)
    assert all(d['id'] and d['source_url'] for d in docs), 'Missing DB identity or official URL'
    checks.append({'query': query, 'seconds': round(time.monotonic()-started, 2),
                   'condition': condition, 'condition_in_prompt': True, 'docs': docs})
    print(json.dumps({'subject': name, 'actual_chat_condition_present': True}, ensure_ascii=False), flush=True)
report = {'actual_chat_checks': checks}
(ROOT / 'answer-quality.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
query = '依据2026年水稻技术方案，纹枯病在什么时候防治？请给出病丛率阈值和适用时期，只回答资料支持的内容。'
prompt, docs, citations = _rag_retrieve(query, crop='水稻')
assert any('20%' in d['text'] for d in docs), 'Generation test lacks required evidence'
assert all(d['title'] == '水稻纹枯病' for d in docs), 'Unrelated disease in year-specific answer evidence'
started = time.monotonic()
answer = get_provider('local').chat([{'role': 'user', 'content': query}], system_prompt=prompt, temperature=0.1)
answer = format_references(answer, citations)
report['generated_answer'] = {'query': query, 'seconds': round(time.monotonic()-started, 2),
                            'answer': answer, 'docs': docs, 'citations': citations,
                            'contains_required_threshold': '20%' in answer,
                            'has_references': '【检索参考资料：' in answer}
(ROOT / 'answer-quality.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'generated_answer_seconds': report['generated_answer']['seconds'],
                  'contains_required_threshold': report['generated_answer']['contains_required_threshold']}, ensure_ascii=False), flush=True)
assert report['generated_answer']['contains_required_threshold'], 'Generated answer missed the verified threshold'
