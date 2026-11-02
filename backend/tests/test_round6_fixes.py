"""Sixth audit regressions, isolated models and upstream responses."""
import asyncio
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch
import httpx
import numpy as np
import torch
from PIL import Image
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database import Base
from app.routers import chat
from app.services.storage_service import StorageService
from app.services import chat_turns
from app.services.ai import local_image
from app.services.ai.ollama import OllamaProvider
from app.services.ai.provider import ProviderManager
from app.services.rag import retriever


class SixthChatTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = StorageService(self.db)
        self.owner = self.storage.create_user('audit', 'unused')
        self.session = self.storage.create_session(self.owner.id)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_snapshot_excludes_future_messages_before_applying_limit(self):
        self.storage.add_message(self.session.id, 'assistant', 'previous')
        current = self.storage.add_message(self.session.id, 'user', 'first question')
        for _ in range(5):
            self.storage.add_message(self.session.id, 'user', 'future question')
        rows = self.storage.get_messages(self.session.id, limit=2, through_sequence=current.sequence)
        self.assertEqual([m.content for m in rows], ['previous','first question'])
        history = chat._history_for_current_turn(self.storage.get_messages(self.session.id), current)
        self.assertEqual([m['content'] for m in history], ['previous','first question'])

    def test_nonstream_failure_returns_502_and_does_not_pollute_next_context(self):
        session_id = self.session.id  # The request now closes its Session before inference.
        provider = SimpleNamespace(chat=lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('upstream lost')))
        with patch.object(chat_turns, 'SessionLocal', side_effect=lambda: Session(self.engine)), \
             patch.object(chat, '_rag_retrieve', return_value=(None,[],[])), patch.object(chat, 'get_provider', return_value=provider):
            with self.assertRaises(HTTPException) as error:
                chat.send_message(chat.ChatMessage(session_id=session_id, content='请给一个简短说明'), {'id':self.owner.id}, self.db)
        self.assertEqual(error.exception.status_code, 502)
        saved = self.storage.get_message(error.exception.headers['X-Message-ID'])
        self.assertTrue(saved.meta['interrupted'])
        current = self.storage.add_message(session_id, 'user', 'try again')
        history = chat._history_for_current_turn(self.storage.get_messages(session_id), current)
        self.assertFalse(any('服务暂时不可用' in m['content'] for m in history))

    def test_ollama_requires_explicit_upstream_completion(self):
        async def run(payload):
            provider = OllamaProvider(base_url='http://audit')
            await provider.client.aclose()
            provider.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request:httpx.Response(200,content=payload)))
            manager = ProviderManager()
            manager.register('local', provider)
            try:
                return [event async for event in manager.stream_chat_with_fallback([])]
            finally:
                await provider.client.aclose()
        for payload in (b'', b'{"message":{"content":"partial"},"done":false}\n'):
            events = asyncio.run(run(payload))
            self.assertEqual(events[-1]['type'], 'error')
            self.assertFalse(any(e['type'] == 'done' for e in events))
        events = asyncio.run(run(b'{"message":{"content":"complete"},"done":true}\n'))
        self.assertEqual(events[-1]['type'], 'done')


class SixthRelevanceTests(unittest.TestCase):
    def test_rank_fusion_never_invents_evidence_scores(self):
        store = SimpleNamespace(_docs=[{'text':'content','metadata':{}}])
        hits = retriever._fuse([],[(0,0.000001)],store,1)
        self.assertEqual(hits[0]['score'], 0)
        for score in (0., -0.1):
            hits = retriever._fuse([{'idx':0,'score':score}],[(0,1.)],store,1)
            self.assertEqual(hits[0]['score'], score)

    def test_lexical_candidates_need_semantic_support_to_pass_chat_gate(self):
        store = SimpleNamespace(_docs=[{'text':'技术资料','metadata':{'source':'audit','title':'技术','crop':'水稻'}}],
                                _vectors=np.asarray([[0.,1.]],dtype=np.float32),count=lambda:1)
        model = SimpleNamespace(encode=lambda *args, **kwargs:np.asarray([[1.,0.]],dtype=np.float32))
        with patch.object(retriever,'get_store',return_value=(store,model)), \
             patch.object(retriever,'_vector_candidates',return_value=[]), \
             patch.object(retriever,'_get_bm25',return_value=SimpleNamespace(search=lambda query, top_k:[(0,0.000001)])), \
             patch.object(chat.settings,'RAG_ENABLED',True), patch.object(chat.settings,'RAG_RERANK',False), \
             patch.object(chat.settings,'RAG_MIN_SCORE',0.2):
            prompt, docs, citations = chat._rag_retrieve('水稻如何防治')
            self.assertEqual(docs, [])
            store._vectors = np.asarray([[1.,0.]],dtype=np.float32)
            prompt, docs, citations = chat._rag_retrieve('水稻如何防治')
            self.assertEqual(len(docs), 1)
            self.assertEqual(docs[0]['score'], 1.)


class SixthImageIsolationTests(unittest.TestCase):
    def test_localization_and_all_other_model_forwards_are_isolated(self):
        class Model(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.features = torch.nn.Sequential(torch.nn.Conv2d(1,1,1,bias=False))
                self.features[0].weight.data.fill_(1.)
                self.gated = False
                self.entered, self.release, self.other_entered = threading.Event(), threading.Event(), threading.Event()
            def forward(self,value):
                first = value[0,0,1,1].item() > 0
                activation = self.features(value)
                if self.gated:
                    if first:
                        self.entered.set()
                        if not self.release.wait(5): raise RuntimeError('test timeout')
                    else:
                        self.other_entered.set()
                score = activation.sum(dim=(1,2,3))
                return torch.stack([score,score*0],dim=1)
        model = Model()
        images = [Image.new('RGB',(100,100),(marker,0,0)) for marker in (10,20)]
        def transform(image):
            value = torch.zeros(1,8,8)
            start = 1 if image.getpixel((0,0))[0] == 10 else 5
            value[0,start:start+2,start:start+2] = 1
            return value
        # This test exercises the shared in-process forward lock. Worker deadlines are
        # covered independently by test_batch5_review_fixes with real subprocesses.
        with patch('app.services.ai.image_worker.multiprocessing.current_process', return_value=SimpleNamespace(name='agri-image-worker')), \
             patch.object(local_image,'_load_model',return_value=(model,['crop|disease','crop|healthy'],transform)), \
             patch.object(local_image,'render_attention_overlay',return_value='audit-overlay'):
            baseline = local_image.localize_disease_regions(images[0])
            self.assertTrue(baseline['success'])
            for other_function in (local_image.localize_disease_regions,local_image.classify_pil_image):
                model.entered.clear(); model.release.clear(); model.other_entered.clear()
                model.gated = True
                attempted = threading.Event()
                def other():
                    attempted.set()
                    return other_function(images[1])
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(local_image.localize_disease_regions, images[0])
                    self.assertTrue(model.entered.wait(5))
                    second = pool.submit(other)
                    try:
                        self.assertTrue(attempted.wait(5))
                        self.assertFalse(model.other_entered.wait(0.2))
                    finally:
                        model.release.set()
                    self.assertEqual(first.result(timeout=10)['boxes'],baseline['boxes'])
                    self.assertTrue(second.result(timeout=10)['success'])
                self.assertTrue(model.other_entered.is_set())
                self.assertEqual(len(model.features[-1]._forward_hooks),0)
                self.assertEqual(len(model.features[-1]._backward_hooks),0)
