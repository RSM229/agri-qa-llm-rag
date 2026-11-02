"""Validate the deployed HTTP search endpoint using a disposable ordinary user."""
import json
import secrets
import sys
import time
from pathlib import Path
import requests

sys.path.insert(0, '/app')
from app.database import SessionLocal
from app.models.db_models import User

base = 'http://127.0.0.1:8000'
for attempt in range(30):
    try:
        if requests.get(base + '/api/health', timeout=2).status_code == 200:
            break
    except requests.RequestException:
        pass
    time.sleep(0.5)
else:
    raise RuntimeError('Backend not ready')

username = 'qa_index_' + secrets.token_hex(6)
password = secrets.token_urlsafe(24)
user_id = None
report = {'checks': []}
try:
    registered = requests.post(base + '/api/auth/register', json={'username': username, 'password': password, 'role': 'user'}, timeout=30)
    registered.raise_for_status()
    user_id = registered.json()['id']
    login = requests.post(base + '/api/auth/login', data={'username': username, 'password': password}, timeout=30)
    login.raise_for_status()
    headers = {'Authorization': 'Bearer ' + login.json()['access_token']}
    for name, threshold in [('二化螟', '8%—10%'), ('稻纵卷叶螟', '150个'), ('三化螟', '40块'),
                            ('纹枯病', '20%'), ('稻曲病', '7—10天'), ('立枯病', '出现症状'), ('福寿螺', '1—2头/平方米')]:
        started = time.monotonic()
        response = requests.post(base + '/api/chat/search', headers=headers,
            json={'session_id': '', 'content': f'水稻{name}什么时候防治，需注意什么？'}, timeout=180)
        response.raise_for_status()
        body = response.json()
        assert body['success'] and body['enabled'], 'Search failed'
        docs = body['results']
        assert any(threshold in d['text'] for d in docs), name
        assert all(d['metadata']['source_url'] and d['metadata']['knowledge_id'] for d in docs)
        assert all('<p' not in d['text'] and 'knowledge-meta' not in d['text'] for d in docs)
        report['checks'].append({'subject': name, 'http_status': response.status_code,
                                'condition_present': True, 'seconds': round(time.monotonic()-started, 2)})
        print(json.dumps(report['checks'][-1], ensure_ascii=False), flush=True)
finally:
    if user_id:
        with SessionLocal() as db:
            db.query(User).filter(User.id == user_id, User.username == username).delete()
            db.commit()
            assert db.query(User).filter(User.id == user_id).count() == 0
        report['temporary_user_removed'] = True
    Path('/tmp/knowledge-quality/deployed-http-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
