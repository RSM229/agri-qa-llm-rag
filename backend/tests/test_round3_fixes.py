"""Isolated regression coverage for third audit findings."""
def test_round3_boundaries():
    """Isolated audit probes: temporary databases/indexes, no production writes."""
    import asyncio
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import patch
    
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.database import Base
    from app.routers.knowledge import list_knowledge_versions
    from app.services.storage_service import StorageService
    from app.services.ai.provider import ProviderManager
    from app.services.rag import retriever
    from app.services.rag.vector_store import LocalVectorStore
    
    results = {}
    from fastapi import HTTPException
    
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        storage = StorageService(db)
        item = storage.create_knowledge(title='公开技术资料', content='AUDIT_PRIVATE_DRAFT', category='disease', status='draft')
        storage.update_knowledge(item.id, content='公开正文', status='published')
        try:
            list_knowledge_versions(item.id, {'id': 'ordinary-reader', 'role': 'user'}, db)
        except HTTPException as exc:
            results['draft_history_denied'] = exc.status_code == 403
        else:
            results['draft_history_denied'] = False
    
    def retrieve_one(query, metadata, filters=None):
        docs = [{'text': '2023年小麦纹枯病防治资料', 'metadata': metadata}]
        store = SimpleNamespace(_docs=docs, count=lambda: len(docs))
        with patch.object(retriever, 'get_store', return_value=(store, None)), patch.object(retriever, '_vector_candidates', return_value=[]), patch.object(retriever, '_get_bm25', return_value=SimpleNamespace(search=lambda query, top_k: [(0, 9)])):
            return retriever.retrieve(query, use_lexical=True, filter_metadata=filters)
    
    hits = retrieve_one('2099年小麦纹枯病防治', {'source_year': 2023, 'crop': '小麦', 'pest_disease': '纹枯病'})
    results['unknown_year_excludes_other_year'] = not hits
    hits = retrieve_one('水稻纹枯病防治', {'crop': '小麦', 'pest_disease': '纹枯病'}, {'crop': '水稻'})
    results['explicit_crop_filter_excludes_other_crop'] = not hits
    
    with TemporaryDirectory() as folder:
        first = LocalVectorStore(folder, 'audit-model')
        first.add(['one'], ['第一条'], [{}], [[1., 0.]])
        cached = LocalVectorStore(folder, 'audit-model')
        key = (folder, 'audit-model')
        retriever._retriever_cache[key] = (cached, None)
        try:
            writer = LocalVectorStore(folder, 'audit-model')
            writer.add(['two'], ['第二条'], [{}], [[0., 1.]])
            live, _ = retriever.get_store(*key)
            results['incremental_import_refreshes_cached_retriever'] = live.count() == 2 and LocalVectorStore(*key).count() == 2
        finally:
            retriever._retriever_cache.pop(key, None)
    
    class BrokenProvider:
        async def stream_chat(self, *args, **kwargs):
            raise RuntimeError('AUDIT_UPSTREAM_FAILURE')
            yield
    
    class HealthyProvider:
        called = False
        async def stream_chat(self, *args, **kwargs):
            self.called = True
            yield {'type': 'message', 'content': 'OK'}
            yield {'type': 'done'}
    
    async def check_provider():
        manager = ProviderManager()
        good = HealthyProvider()
        manager.register('broken', BrokenProvider())
        manager.register('healthy', good)
        events = [event async for event in manager.stream_chat_with_fallback([])]
        results['fallback_completed'] = good.called and events[-1]['type'] == 'done' and any(e.get('content') == 'OK' for e in events)
        manager = ProviderManager()
        manager.register('broken', BrokenProvider())
        events = [event async for event in manager.stream_chat_with_fallback([])]
        results['failure_is_error_without_done'] = events[-1]['type'] == 'error' and not any(e['type'] == 'done' for e in events)
        class PartialProvider:
            async def stream_chat(self, *args, **kwargs):
                yield {'type': 'message', 'content': 'partial'}
                raise RuntimeError('lost connection')
        manager = ProviderManager()
        good = HealthyProvider()
        manager.register('partial', PartialProvider())
        manager.register('healthy', good)
        events = [event async for event in manager.stream_chat_with_fallback([])]
        results['partial_failure_does_not_mix_fallback'] = not good.called and events[-1]['type'] == 'error'
    
    asyncio.run(check_provider())
    assert all(results.values()), results
