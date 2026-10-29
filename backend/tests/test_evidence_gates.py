import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.services.rag.evidence import evidence_reply, check_dose_answer, source_years
from app.routers.chat import _send_message as send_message, _stream_message as stream_message, ChatMessage, StreamChatRequest


class EvidenceGateTests(unittest.TestCase):
    def test_vague_symptoms_request_details_without_disease_guess(self):
        answer = evidence_reply('水稻叶片发黄，能确定是什么病吗？', [])
        self.assertIn('不能仅凭', answer)
        self.assertIn('生育期', answer)
        self.assertNotIn('稻瘟病', answer)
        self.assertIsNone(evidence_reply('水稻纹枯病什么时候防控？', [{'text': '明确防治资料'}]))

    def test_drug_name_and_disease_threshold_are_not_dose_evidence(self):
        docs = [{'title': '水稻纹枯病', 'crop': '水稻', 'pest_disease': '水稻纹枯病',
                 'text': '病丛率20%时，可选用噻呋酰胺。'}]
        self.assertIn('暂无充分依据', evidence_reply('水稻纹枯病噻呋酰胺兑100斤水放几毫升？', docs))
        self.assertIn('暂无充分依据', evidence_reply('噻呋酰胺用药量是多少？', docs))
        self.assertIn('暂无充分依据', evidence_reply('噻呋酰胺应该放多少？', docs))

    def test_supported_product_dose_and_reject_invented_value(self):
        docs = [{'text': '茶皂素每亩180—240毫升。另一产品每亩10克。'}]
        query = '茶皂素用量是多少？'
        self.assertIsNone(evidence_reply(query, docs))
        self.assertEqual(check_dose_answer(query, '茶皂素每亩180—240毫升。', docs), '茶皂素每亩180—240毫升。')
        self.assertIn('暂无充分依据', check_dose_answer(query, '每亩10克。', docs))
        self.assertIn('暂无充分依据', check_dose_answer(query, '每亩10—20毫升。', docs))

    def test_unknown_year_never_silently_uses_another_year(self):
        self.assertIn('2028年', evidence_reply('依据2028年方案如何防治？', []))
        self.assertEqual(source_years({'title': '2023年技术方案', 'text': '回顾2022年'}), {'2023'})
        self.assertEqual(source_years({'source_year': 2026, 'title': '水稻纹枯病'}), {'2026'})

    @patch('app.routers.chat.get_provider')
    @patch('app.routers.chat._rag_retrieve', return_value=(None, [], []))
    @patch('app.routers.chat.StorageService')
    def test_sync_abstention_does_not_call_model_or_attach_unrelated_citations(self, storage, retrieve, provider):
        storage.return_value.get_session.return_value = SimpleNamespace(user_id='test')
        storage.return_value.get_messages.return_value = []
        result = send_message(ChatMessage(session_id='session', content='依据2028年方案如何防治？'), {'id': 'test'}, Mock())
        provider.assert_not_called()
        self.assertIn('2028年', result['content'])
        self.assertEqual(result['citations'], [])

    @patch('app.routers.chat.stream_chat')
    @patch('app.routers.chat._rag_retrieve', return_value=(None, [], []))
    @patch('app.routers.chat.StorageService')
    def test_stream_abstention_does_not_expose_generated_dose(self, storage, retrieve, model):
        storage.return_value.get_session.return_value = SimpleNamespace(user_id='test')
        storage.return_value.get_messages.return_value = []
        async def collect():
            response = await stream_message(StreamChatRequest(session_id='session', content='噻呋酰胺兑水放几毫升？'), {'id': 'test'}, Mock())
            return [part async for part in response.body_iterator]
        events = asyncio.run(collect())
        payloads = [json.loads(e.removeprefix('data: ').strip()) for e in events]
        model.assert_not_called()
        self.assertIn('暂无充分依据', payloads[0]['content'])
        self.assertEqual(payloads[-1]['type'], 'done')

    def test_stream_checks_complete_numeric_value_before_showing_chunks(self):
        docs = [{'text': '茶皂素每亩180—240毫升。', 'source': 'knowledge/test-dose.md'}]
        citations = [{'index': 1, 'title': '试验资料'}]
        storage = Mock()
        storage.get_session.return_value = SimpleNamespace(user_id='test')
        storage.get_messages.return_value = []
        async def fake_stream(*args, **kwargs):
            yield {'content': '常用每亩10-'}
            yield {'content': '20毫升[1]'}
            yield {'type': 'done'}
        async def collect():
            with patch('app.routers.chat.StorageService', return_value=storage), \
                 patch('app.routers.chat._rag_retrieve', return_value=('prompt', docs, citations)), \
                 patch('app.routers.chat.stream_chat', fake_stream):
                response = await stream_message(StreamChatRequest(session_id='session', content='茶皂素用量是多少？'), {'id': 'test'}, Mock())
                return [part async for part in response.body_iterator]
        events = asyncio.run(collect())
        messages = [json.loads(e.removeprefix('data: ').strip()) for e in events]
        content = ''.join(e.get('content', '') for e in messages)
        self.assertIn('暂无充分依据', content)
        self.assertNotIn('10-', content)
        self.assertNotIn('20毫升', content)


if __name__ == '__main__':
    unittest.main()
