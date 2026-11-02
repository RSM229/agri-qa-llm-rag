"""Verify deployed dose/year gates through real sync and streaming APIs."""
import json
import secrets
import sys
import time
from pathlib import Path
import requests

sys.path.insert(0, '/app')
from app.database import SessionLocal
from app.models.db_models import User, ChatSession, Message

base = 'http://127.0.0.1:8000'
username = 'qa_evidence_' + secrets.token_hex(6)
password = secrets.token_urlsafe(24)
user_id = session_id = None
report = {'checks': []}
try:
    for attempt in range(30):
        try:
            if requests.get(base + '/api/health', timeout=2).status_code == 200:
                break
        except requests.RequestException:
            pass
        time.sleep(0.5)
    response = requests.post(base + '/api/auth/register', json={'username': username, 'password': password}, timeout=30)
    response.raise_for_status()
    user_id = response.json()['id']
    # This disposable fixture is the only account altered; no real phone is used.
    with SessionLocal() as db:
        user = db.query(User).filter(User.id == user_id, User.username == username).one()
        user.phone = 'qa-fixture-' + secrets.token_hex(4)
        db.commit()
    response = requests.post(base + '/api/auth/login', data={'username': username, 'password': password}, timeout=30)
    response.raise_for_status()
    headers = {'Authorization': 'Bearer ' + response.json()['access_token']}
    response = requests.post(base + '/api/sessions', headers=headers, json={'title': 'Temporary evidence verification'}, timeout=30)
    response.raise_for_status()
    session_id = response.json()['id']
    for year in (2023, 2028):
        response = requests.post(base + '/api/chat/search', headers=headers,
            json={'session_id': session_id, 'content': f'依据{year}年水稻技术方案，纹枯病如何防治？'}, timeout=180)
        response.raise_for_status()
        result = response.json()
        assert result['success']
        docs = result['results']
        if year == 2023:
            assert docs and all(str(year) in str(d['metadata'].get('title', '')) for d in docs)
        else:
            assert not docs
        report['checks'].append({'case': f'year_{year}', 'results': docs, 'passed': True})
        print(f'year_{year} passed', flush=True)
    dose = '水稻纹枯病噻呋酰胺兑100斤水放几毫升？资料未提及剂量时请明确说明。'
    for query, conditions, name in [
        ('水稻二化螟和稻纵卷叶螟分别到什么程度需要防治？', ['8%—10%', '150个'], 'comparison_pests_search'),
        ('水稻纹枯病和稻曲病分别什么时候防治？', ['20%', '7—10天'], 'comparison_diseases_search'),
        ('纹枯病', ['20%'], 'short_name_search'),
    ]:
        response = requests.post(base + '/api/chat/search', headers=headers,
            json={'session_id': session_id, 'content': query}, timeout=180)
        response.raise_for_status()
        results = response.json()['results']
        assert all(any(value in d['text'] for d in results) for value in conditions), name
        report['checks'].append({'case': name, 'results': results, 'passed': True})
        print(name + ' passed', flush=True)
    vague = '水稻叶片发黄，能确定是什么病吗？'
    for endpoint in ('/api/chat', '/api/chat/stream'):
        response = requests.post(base + endpoint, headers=headers,
            json={'session_id': session_id, 'content': vague}, timeout=180)
        response.raise_for_status()
        content = response.json()['content'] if endpoint == '/api/chat' else ''.join(
            json.loads(line[6:]).get('content', '') for line in response.text.splitlines() if line.startswith('data: '))
        assert '不能仅凭' in content and '生育期' in content and '稻瘟病' not in content
        report['checks'].append({'case': 'vague_' + endpoint.split('/')[-1], 'answer': content, 'passed': True})
        print('vague ' + endpoint + ' passed', flush=True)
    started = time.monotonic()
    response = requests.post(base + '/api/chat', headers=headers,
        json={'session_id': session_id, 'content': '水稻二化螟和稻纵卷叶螟分别到什么程度需要防治？只回答两者阈值和时期。'}, timeout=600)
    response.raise_for_status()
    generated = response.json()
    assert all(value in generated['content'] for value in ('8%', '10%', '150')), generated['content']
    report['checks'].append({'case': 'comparison_pests_answer', 'answer': generated, 'seconds': round(time.monotonic()-started, 2), 'passed': True})
    print('comparison_pests_answer passed', flush=True)
    for endpoint, query, name in [('/api/chat', dose, 'sync_missing_dose'),
                                  ('/api/chat/stream', dose, 'stream_missing_dose'),
                                  ('/api/chat/stream', '依据2028年水稻技术方案，纹枯病如何防治？', 'stream_missing_year')]:
        started = time.monotonic()
        response = requests.post(base + endpoint, headers=headers, json={'session_id': session_id, 'content': query}, timeout=180)
        response.raise_for_status()
        if endpoint.endswith('stream'):
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
            assert events[-1]['type'] == 'done'
            content = ''.join(e.get('content', '') for e in events if e['type'] == 'message')
            assert not any(e['type'] == 'sources' for e in events)
        else:
            content = response.json()['content']
            assert response.json()['citations'] == []
        assert '暂无充分依据' in content and '10-20' not in content and '10—20' not in content
        if 'year' in name:
            assert '2028' in content and '其他年份' in content
        report['checks'].append({'case': name, 'answer': content, 'seconds': round(time.monotonic()-started, 2), 'passed': True})
        print(name + ' passed', flush=True)
    started = time.monotonic()
    response = requests.post(base + '/api/chat', headers=headers,
        json={'session_id': session_id, 'content': '依据2026年水稻方案，纹枯病什么时候防治？只回答病丛率阈值和时期。'}, timeout=600)
    response.raise_for_status()
    answer = response.json()
    report['supported_answer_attempt'] = answer
    assert '20%' in answer['content'] and answer['citations'], answer['content']
    assert all(str(c['source_year']) == '2026' for c in answer['citations'])
    report['checks'].append({'case': 'supported_2026_answer', 'answer': answer, 'seconds': round(time.monotonic()-started, 2), 'passed': True})
    print('supported_2026_answer passed', flush=True)
finally:
    if user_id:
        with SessionLocal() as db:
            if session_id:
                db.query(Message).filter(Message.session_id == session_id).delete()
                db.query(ChatSession).filter(ChatSession.id == session_id, ChatSession.user_id == user_id).delete()
            db.query(User).filter(User.id == user_id, User.username == username).delete()
            db.commit()
            assert db.query(User).filter(User.id == user_id).count() == 0
        report['temporary_data_removed'] = True
    Path('/tmp/knowledge-quality/evidence-http-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
