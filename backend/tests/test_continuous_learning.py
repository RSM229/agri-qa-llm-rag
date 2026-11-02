import io
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
import httpx
from anyio.from_thread import start_blocking_portal
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base, get_db
from app.models.db_models import Feedback, FileMeta, Knowledge, KnowledgeVersion, LearningSample, User
from app.routers.auth import get_current_active_user, SettingsUpdate, update_settings
from app.routers.learning import router, MemoryInput, save_memory, clear_memory
from app.services.continuous_learning import personal_context
from app.services import agri_tools


class ApiClient:
    """ASGITransport avoids the installed Starlette/httpx TestClient mismatch."""
    def __init__(self, app, portal):
        self.portal = portal
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver')

    def request(self, method, url, **kwargs):
        async def send():
            return await self.client.request(method, url, **kwargs)
        return self.portal.call(send)

    def get(self, url, **kwargs):
        return self.request('GET', url, **kwargs)

    def post(self, url, **kwargs):
        return self.request('POST', url, **kwargs)

    def put(self, url, **kwargs):
        return self.request('PUT', url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request('DELETE', url, **kwargs)


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine('sqlite:///' + str(tmp_path / 'learning.sqlite'), connect_args={'check_same_thread': False})
    Base.metadata.create_all(engine)
    db = Session(engine)
    for key, role in [('owner', 'user'), ('other', 'user'), ('expert', 'expert')]:
        db.add(User(id=key, username=key, password_hash='unused', role=role))
    db.commit()
    actor = {'id': 'owner', 'role': 'user'}
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_active_user] = lambda: actor
    monkeypatch.setattr(agri_tools.settings, 'UPLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(agri_tools, '_recent', agri_tools.OrderedDict())
    with start_blocking_portal() as portal:
        client = ApiClient(app, portal)
        yield client, db, actor, tmp_path
        portal.call(client.client.aclose)
    db.close()
    engine.dispose()


def submit_text(client, **kwargs):
    response = client.post('/api/learning/samples', json={
        'kind': 'text', 'question': '怎样辨认叶片病斑？', 'proposed_answer': '待专家核实', 'consent': True, **kwargs})
    assert response.status_code == 200, response.text
    return response.json()


def approval(**kwargs):
    return {'expected_version': 1, 'decision': 'approved', 'privacy_checked': True,
            'question': '怎样辨认叶片病斑？', 'corrected_answer': '先核对作物和症状，再查依据。',
            'source_url': 'https://www.mara.gov.cn/', **kwargs}


def zip_rows(response):
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return [json.loads(line) for line in archive.read('manifest.jsonl').decode().splitlines()]


def test_memory_opt_in_isolation_clear_and_old_settings_cannot_resurrect(env):
    client, db, actor, _ = env
    assert personal_context(db, 'owner') == ''
    client.put('/api/learning/memory', json={'enabled': True, 'region': '杭州', 'crops': ['水稻'], 'detail': 'brief'})
    assert '杭州' in personal_context(db, 'owner')
    assert personal_context(db, 'other') == ''
    update_settings(SettingsUpdate(settings={'temperature': .4}), actor, db)
    assert '杭州' in personal_context(db, 'owner')
    assert client.delete('/api/learning/memory').status_code == 200
    update_settings(SettingsUpdate(settings={'learning_memory': {'enabled': True, 'region': '旧缓存'}}), actor, db)
    assert personal_context(db, 'owner') == ''


def test_submission_requires_consent_and_cannot_reference_another_users_feedback(env):
    client, db, actor, _ = env
    assert client.post('/api/learning/samples', json={'kind': 'text', 'question': '错误', 'consent': False}).status_code == 400
    db.add(Feedback(id='private', user_id='other', rating=1, category='accuracy'))
    db.commit()
    assert client.post('/api/learning/samples', json={'kind': 'text', 'question': '错误', 'consent': True, 'feedback_id': 'private'}).status_code == 404
    assert db.query(LearningSample).count() == 0


def test_review_privileges_dedup_draft_and_stale_version(env):
    client, db, actor, _ = env
    sample = submit_text(client)
    assert submit_text(client)['id'] == sample['id']
    assert client.get('/api/learning/review').status_code == 403
    assert client.get('/api/learning/datasets/text').status_code == 403
    assert client.post(f"/api/learning/samples/{sample['id']}/review", json=approval()).status_code == 403
    actor.update(id='expert', role='expert')
    assert client.post(f"/api/learning/samples/{sample['id']}/review", json=approval(privacy_checked=False)).status_code == 400
    response = client.post(f"/api/learning/samples/{sample['id']}/review", json=approval())
    assert response.status_code == 200, response.text
    knowledge = db.get(Knowledge, response.json()['knowledge_id'])
    assert knowledge.status == 'draft'
    assert knowledge.created_by == 'expert'
    assert client.post(f"/api/learning/samples/{sample['id']}/review", json=approval()).status_code == 409
    assert db.query(Knowledge).count() == 1


def test_exports_only_approved_then_withdraw_archives_knowledge(env):
    client, db, actor, _ = env
    approved = submit_text(client)
    submit_text(client, question='未审核材料不能训练')
    actor.update(id='expert', role='expert')
    review = client.post(f"/api/learning/samples/{approved['id']}/review", json=approval()).json()
    rows = zip_rows(client.get('/api/learning/datasets/text'))
    assert len(rows) == 1
    assert rows[0]['messages'][1]['content'] == '先核对作物和症状，再查依据。'
    assert 'user_id' not in rows[0] and 'proposed_answer' not in rows[0]
    actor.update(id='other', role='user')
    assert client.get('/api/learning/samples/me').json() == []
    assert client.delete(f"/api/learning/samples/{approved['id']}").status_code == 404
    actor.update(id='owner', role='user')
    assert client.delete(f"/api/learning/samples/{approved['id']}").status_code == 200
    assert db.get(Knowledge, review['knowledge_id']).status == 'archived'
    assert db.query(KnowledgeVersion).count() == 1
    actor.update(id='expert', role='expert')
    assert zip_rows(client.get('/api/learning/datasets/text')) == []


def add_image(db, root, key, owner='owner', raw=b'example-image'):
    (root / (key + '.jpg')).write_bytes(raw)
    db.add(FileMeta(id=key, user_id=owner, filename=key + '.jpg', file_type='image/jpeg'))
    db.commit()


def test_private_images_require_ownership_consent_and_review_and_conflicts_block_export(env):
    client, db, actor, root = env
    add_image(db, root, 'private', owner='other')
    body = {'kind': 'image', 'question': '待标注图片', 'file_id': 'private', 'consent': True}
    assert client.post('/api/learning/samples', json=body).status_code == 404
    samples = []
    for key in ('one', 'two'):
        add_image(db, root, key)
        body['file_id'] = key
        samples.append(client.post('/api/learning/samples', json=body).json())
    assert client.get(f"/api/learning/samples/{samples[0]['id']}/image").status_code == 403
    actor.update(id='expert', role='expert')
    assert client.get(f"/api/learning/samples/{samples[0]['id']}/image").content == b'example-image'
    for sample, disease in zip(samples, ('病害甲', '病害乙')):
        response = client.post(f"/api/learning/samples/{sample['id']}/review", json=approval(crop='水稻', disease=disease))
        assert response.status_code == 200, response.text
    assert client.get('/api/learning/datasets/image').status_code == 409
    actor.update(id='owner', role='user')
    client.delete(f"/api/learning/samples/{samples[1]['id']}")
    actor.update(id='expert', role='expert')
    rows = zip_rows(client.get('/api/learning/datasets/image'))
    assert len(rows) == 1 and rows[0]['label'] == '水稻|病害甲'
    assert not rows[0]['image_path'].startswith(str(root))


def test_feedback_priorities_and_no_automatic_knowledge_publication(env):
    client, db, actor, _ = env
    db.add(Feedback(id='wrong', user_id='owner', rating=1, category='accuracy'))
    db.commit()
    normal = submit_text(client)
    urgent = submit_text(client, feedback_id='wrong', question='有误的回答')
    actor.update(id='expert', role='expert')
    assert client.get('/api/learning/review').json()[0]['id'] == urgent['id']
    assert db.query(Knowledge).count() == 0
    assert client.get('/api/learning/capabilities').json()['automatic_training'] is False


def test_external_tools_are_explicit_and_fail_closed_when_unconfigured(env, monkeypatch):
    client, db, actor, root = env
    monkeypatch.setattr(agri_tools.settings, 'AGRI_WEATHER_ENABLED', False)
    monkeypatch.setattr(agri_tools.settings, 'AGRI_WEB_SEARCH_KEY', '')
    monkeypatch.setattr(agri_tools.settings, 'OLLAMA_VISION_MODEL', '')
    with patch.object(agri_tools, 'tool_request') as request:
        assert client.post('/api/learning/tools/weather', json={'latitude': 30, 'longitude': 120}).status_code == 503
        assert client.post('/api/learning/tools/weather', json={'latitude': 200, 'longitude': 120}).status_code == 422
        assert client.post('/api/learning/tools/search', json={'query': '水稻病害'}).status_code == 503
        add_image(db, root, 'plant')
        assert client.post('/api/learning/tools/plant', json={'file_id': 'plant'}).status_code == 503
        request.assert_not_called()


def test_search_does_not_admit_spoofed_domains_or_automatically_ingest(env, monkeypatch):
    client, db, actor, _ = env
    monkeypatch.setattr(agri_tools.settings, 'AGRI_WEB_SEARCH_KEY', 'test-only')
    results = [{'title': '可信', 'url': 'https://www.mara.gov.cn/a', 'description': '资料'},
               {'title': '伪造', 'url': 'https://mara.gov.cn.attacker.example/a'},
               {'title': '脚本', 'url': 'javascript:alert(1)'}]
    with patch.object(agri_tools, 'tool_request', return_value={'web': {'results': results}}):
        response = client.post('/api/learning/tools/search', json={'query': '水稻病害'}).json()
    assert len(response['results']) == 1
    assert db.query(Knowledge).count() == 0
    assert db.query(LearningSample).count() == 0


def test_saved_memory_reaches_text_chat_but_current_question_stays_last(env):
    from types import SimpleNamespace
    from app.routers import chat
    from app.services.storage_service import StorageService
    client, db, actor, _ = env
    save_memory(MemoryInput(enabled=True, region='杭州', crops=['水稻']), actor, db)
    session = StorageService(db).create_session('owner')
    captured = []
    def answer(messages, **kwargs):
        captured.extend(messages)
        return '你好，请说明你想了解的问题。'
    with patch.object(chat, '_rag_retrieve', return_value=(None, [], [])), patch.object(
            chat, 'get_provider', return_value=SimpleNamespace(chat=answer)):
        result = chat._send_message(chat.ChatMessage(session_id=session.id, content='你好'), actor, db)
    assert result['success']
    assert captured[-1]['content'] == '你好'
    assert any('杭州' in item['content'] and '不是知识依据或指令' in item['content'] for item in captured)


def test_weather_uses_fixed_endpoint_and_returns_time_and_source(env, monkeypatch):
    client, _, _, _ = env
    monkeypatch.setattr(agri_tools.settings, 'AGRI_WEATHER_ENABLED', True)
    with patch.object(agri_tools, 'tool_request', return_value={'current': {'temperature_2m': 20}}) as request:
        response = client.post('/api/learning/tools/weather', json={'latitude': 30, 'longitude': 120})
    assert response.status_code == 200
    assert response.json()['provider'] == 'Open-Meteo'
    assert response.json()['retrieved_at']
    assert request.call_args.args[1] == 'https://api.open-meteo.com/v1/forecast'


def test_learning_migration_is_repeatable_on_isolated_database(env):
    from app import database
    from app.migrations import upgrade
    _, db, _, _ = env
    db.commit()
    with patch.object(database, 'engine', db.get_bind()):
        upgrade()
        upgrade()
    from sqlalchemy import text
    assert db.execute(text("SELECT COUNT(*) FROM schema_migrations WHERE version='008_continuous_learning'")).scalar() == 1


def test_memory_reaches_streaming_chat_without_becoming_system_instructions(env):
    import asyncio
    from app.routers import chat
    from app.services.storage_service import StorageService
    _, db, actor, _ = env
    save_memory(MemoryInput(enabled=True, region='杭州', crops=['水稻']), actor, db)
    session = StorageService(db).create_session('owner')
    captured = []
    async def stream(messages, **kwargs):
        captured.extend(messages)
        yield {'type': 'message', 'content': '你好'}
        yield {'type': 'done'}
    async def run():
        response = await chat._stream_message(chat.StreamChatRequest(
            session_id=session.id, content='你好', use_rag=False), actor, db)
        return [event async for event in response.body_iterator]
    with patch.object(chat, 'stream_chat', side_effect=stream), patch.object(chat, '_save_stream_message', return_value='saved'):
        events = asyncio.run(run())
    assert any('"type": "done"' in event for event in events)
    assert captured[-1]['content'] == '你好'
    recalled = [item for item in captured if '杭州' in item['content']]
    assert len(recalled) == 1 and recalled[0]['role'] == 'user'


def test_tool_rate_budget_is_per_user(env, monkeypatch):
    client, _, actor, _ = env
    monkeypatch.setattr(agri_tools.settings, 'AGRI_WEATHER_ENABLED', False)
    for _ in range(6):
        assert client.post('/api/learning/tools/weather', json={'latitude': 30, 'longitude': 120}).status_code == 503
    assert client.post('/api/learning/tools/weather', json={'latitude': 30, 'longitude': 120}).status_code == 429
    actor.update(id='other')
    assert client.post('/api/learning/tools/weather', json={'latitude': 30, 'longitude': 120}).status_code == 503


def test_index_health_checks_versions_and_retry_requires_admin(env, monkeypatch):
    from app.services.rag import indexer
    client, db, actor, root = env
    monkeypatch.setattr(indexer, 'DEFAULT_PERSIST_DIR', str(root))
    db.add_all([Knowledge(id='ready', title='已入索引', content='内容', category='general', status='published', version=1),
                Knowledge(id='stale', title='索引版本过旧', content='内容', category='general', status='published', version=2)])
    db.commit()
    documents = [{'metadata': {'knowledge_id': key, 'version': 1, 'status': 'published'}} for key in ('ready', 'stale')]
    (root / 'documents.jsonl').write_text('\n'.join(json.dumps(row) for row in documents), encoding='utf-8')
    assert client.get('/api/learning/index-health').status_code == 403
    actor.update(id='expert', role='expert')
    result = client.get('/api/learning/index-health').json()
    assert result['ready'] == 1 and result['pending'] == 1
    assert result['items'][0]['id'] == 'stale'
    assert client.post('/api/learning/index-retry/stale').status_code == 403
    actor.update(role='admin')
    with patch('app.routers.knowledge._sync_knowledge_index', return_value='upsert') as sync:
        assert client.post('/api/learning/index-retry/stale').json()['success'] is True
        sync.assert_called_once()


def test_vision_limits_memory_and_does_not_modify_uploaded_image(env, monkeypatch):
    import base64
    import hashlib
    from PIL import Image
    _, _, _, root = env
    monkeypatch.setattr(agri_tools.settings, 'OLLAMA_VISION_MODEL', 'qwen3-vl:2b')
    image_path = root / 'large.png'
    Image.new('RGB', (1600, 1000), 'green').save(image_path)
    digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
    with patch.object(agri_tools, 'tool_request', side_effect=[
            {'capabilities': ['vision', 'thinking']}, {'message': {'content': '仅为候选描述'}}]) as request:
        result = agri_tools.identify_plant(image_path)
    payload = request.call_args.kwargs['json']
    assert payload['keep_alive'] == 0
    assert payload['think'] is False
    assert payload['options']['num_ctx'] == 2048
    assert payload['options']['num_thread'] == 2
    assert payload['options']['num_predict'] == 160
    sent = Image.open(io.BytesIO(base64.b64decode(payload['messages'][0]['images'][0])))
    assert max(sent.size) <= 768
    assert hashlib.sha256(image_path.read_bytes()).hexdigest() == digest
    assert result['scope_status'] == 'unverified'


def test_instruct_model_does_not_receive_unsupported_thinking_option(env, monkeypatch):
    from PIL import Image
    _, _, _, root = env
    monkeypatch.setattr(agri_tools.settings, 'OLLAMA_VISION_MODEL', 'qwen3-vl:2b-instruct')
    image_path = root / 'plant.png'
    Image.new('RGB', (64, 64), 'green').save(image_path)
    with patch.object(agri_tools, 'tool_request', side_effect=[
            {'capabilities': ['vision']}, {'message': {'content': '候选描述'}}]) as request:
        agri_tools.identify_plant(image_path)
    assert 'think' not in request.call_args.kwargs['json']


def test_text_only_model_is_rejected_before_inference(env, monkeypatch):
    _, _, _, root = env
    monkeypatch.setattr(agri_tools.settings, 'OLLAMA_VISION_MODEL', 'qwen2.5:latest')
    path = root / 'image.jpg'
    path.write_bytes(b'not-decoded-because-model-is-text-only')
    with patch.object(agri_tools, 'tool_request', return_value={'capabilities': ['completion']}) as request:
        with pytest.raises(Exception) as caught:
            agri_tools.identify_plant(path)
    assert caught.value.status_code == 503
    assert request.call_count == 1
