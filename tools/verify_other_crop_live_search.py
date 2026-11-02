"""Check deployed public and authenticated search without creating chat messages."""
import json
import secrets
import sys
from pathlib import Path
import requests

sys.path.insert(0, '/app')
from app.database import SessionLocal
from app.models.db_models import User

base = 'http://127.0.0.1:8000'
username = 'qa_crops_' + secrets.token_hex(6)
password = secrets.token_urlsafe(24)
user_id = None
report = {'checks': []}
try:
    response = requests.post(base + '/api/auth/register', json={'username': username, 'password': password}, timeout=30)
    response.raise_for_status()
    user_id = response.json()['id']
    response = requests.post(base + '/api/auth/login', data={'username': username, 'password': password}, timeout=30)
    response.raise_for_status()
    headers = {'Authorization': 'Bearer ' + response.json()['access_token']}
    for query, values in [
        ('小麦纹枯病何时防治？', ['10%']),
        ('玉米大斑病何时防治？', ['7—10天']),
        ('马铃薯晚疫病块茎形成期间隔几天施药？', ['7—10天']),
        ('水稻纹枯病和小麦纹枯病分别何时防治？', ['10%', '20%']),
    ]:
        response = requests.post(base + '/api/chat/search', headers=headers,
            json={'session_id': '', 'content': query}, timeout=180)
        response.raise_for_status()
        body = response.json()
        assert body['success']
        assert all(any(value in d['text'] for d in body['results']) for value in values), query
        assert all(d['metadata'].get('source_url') for d in body['results'])
        if '水稻' in query and '小麦' in query:
            assert {d['metadata'].get('crop') for d in body['results']} >= {'水稻', '小麦'}
        report['checks'].append({'query': query, 'passed': True, 'results': body['results']})
        print(query + ' passed', flush=True)
finally:
    if user_id:
        with SessionLocal() as db:
            db.query(User).filter(User.id == user_id, User.username == username).delete()
            db.commit()
            assert db.query(User).filter(User.id == user_id).count() == 0
        report['temporary_user_removed'] = True
    Path('/tmp/other-crops/http-search-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
