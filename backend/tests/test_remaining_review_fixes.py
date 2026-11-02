"""Regression coverage for the remaining batch 9 evaluation failures."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch, Mock

import httpx
from evaluation import run_all, qa_eval, qa_generation_eval as generation
from evaluation import generate_report, asr_eval, stability_test, system_eval


class RemainingEvaluationTests(unittest.TestCase):
    def test_orchestrator_propagates_failure_without_generating_stale_summary(self):
        with patch.object(sys, 'argv', ['eval', '--skip-image', '--skip-asr']), \
             patch.object(run_all, 'run', return_value=2), patch.object(run_all.subprocess, 'run') as report:
            self.assertEqual(run_all.main(), 1)
            report.assert_not_called()

    def test_orchestrator_propagates_report_failure(self):
        with patch.object(sys, 'argv', ['eval', '--skip-image', '--skip-asr']), \
             patch.object(run_all, 'run', return_value=0), \
             patch.object(run_all.subprocess, 'run', return_value=SimpleNamespace(returncode=3)):
            self.assertEqual(run_all.main(), 1)

    def test_legacy_qa_keeps_errors_and_does_not_label_length_as_accuracy(self):
        rows = [{'question': 'q', 'answer': '参考答案'}, {'question': 'q2', 'answer': '参考答案'}]
        with patch.object(generation, '_default_endpoint', return_value=('local', 'key', 'model')), \
             patch.object(generation, 'build_request_messages', return_value=[]), \
             patch.object(generation, 'chat_completion', side_effect=['unrelated ' * 10, RuntimeError('failed')]):
            result = qa_eval.evaluate_llm(rows, 2)
        self.assertEqual(result['samples'], 2)
        self.assertEqual(result['errors'], 1)
        self.assertEqual(result['keyword_coverage'], 0)
        self.assertIsNone(result['answer_accuracy'])
        self.assertIsNone(result['pass'])
        self.assertFalse(generation.keyword_judge('', 'long irrelevant answer ' * 5))

    def test_summary_uses_actual_latency_and_failure_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            reports = {'qa_report': {'avg_retrieval_latency_s': 0.2},
                       'image_report': {'avg_inference_latency_s': 8.5},
                       'asr_report': {'asr_accuracy_1_cer': 100, 'failed_samples': 2}}
            with patch.object(sys, 'argv', ['report']), \
                 patch.object(generate_report, 'REPORT_DIR', folder), \
                 patch.object(generate_report, 'AUTO_MD', str(Path(folder, 'summary.md'))), \
                 patch.object(generate_report, 'load_report', side_effect=lambda name: reports[name]), \
                 patch.object(generate_report, '_freshness', return_value=(None, None)):
                generate_report.main()
            body = Path(folder, 'summary.md').read_text(encoding='utf-8')
            self.assertIn('8.5；FAIL', body)
            self.assertIn('缺少有效测量；未验证', body)
            self.assertIn('| asr | 方言识别可取率(1-CER) | >= 75% | 100% | FAIL |', body)
            self.assertNotIn('各模块推理/检索延迟低于 3s 目标', body)

    def test_asr_failure_stays_in_overall_denominator(self):
        pipe = Mock(side_effect=[{'text': 'warmup'}, {'text': '正确'}, RuntimeError('inference failed')])
        with patch.object(sys, 'argv', ['asr']), patch.object(asr_eval, 'load_pipeline', return_value=pipe), \
             patch.object(asr_eval, 'iter_corpus', return_value=[]), \
             patch.object(asr_eval, 'select_utterances', return_value=([('a', b'a', '正确'), ('b', b'b', '正确')], 0)), \
             patch.object(asr_eval, 'write_report', return_value='unused') as write:
            self.assertEqual(asr_eval.main(), 1)
        report = write.call_args.args[0]
        self.assertEqual(report['samples'], 2)
        self.assertEqual(report['failed_samples'], 1)
        self.assertEqual(report['pass_rate_cer_le25'], 50)
        self.assertEqual(report['avg_cer'], 0)
        self.assertFalse(report['pass_target_75'])
        self.assertEqual(len(report['utterance_results']), 2)

    def test_asr_all_failures_still_write_report(self):
        with patch.object(sys, 'argv', ['asr']), \
             patch.object(asr_eval, 'load_pipeline', return_value=Mock(side_effect=RuntimeError('offline'))), \
             patch.object(asr_eval, 'iter_corpus', return_value=[]), \
             patch.object(asr_eval, 'select_utterances', return_value=([('a', b'a', '正确')], 0)), \
             patch.object(asr_eval, 'write_report', return_value='unused') as write:
            self.assertEqual(asr_eval.main(), 1)
        report = write.call_args.args[0]
        self.assertIsNone(report['avg_cer'])
        self.assertEqual(report['failed_samples'], 1)

    def test_stability_rejects_business_error_and_missing_done(self):
        for payload, expected in [
            ('data: {"type":"error"}\n\n', False),
            ('data: {"type":"message","content":"partial"}\n\n', False),
            ('data: {"type":"message","content":"ok"}\n\ndata: {"type":"done"}\n\n', True)]:
            response = Mock(status=200)
            response.read.return_value = payload.encode()
            with patch.object(stability_test, 'urlopen') as open_url:
                open_url.return_value.__enter__.return_value = response
                result = stability_test.api_post('http://test', '/api/chat/stream', {}, 'test-token')
            self.assertEqual(result['ok'], expected)

    def test_stability_requires_valid_identity_and_creates_dedicated_sessions(self):
        with patch.object(sys, 'argv', ['stability', '--token', 'invalid']), \
             patch.object(stability_test, 'api_get', return_value={'ok': False}), \
             patch.object(stability_test, 'run_single_round') as run:
            self.assertEqual(stability_test.main(), 1)
            run.assert_not_called()
        with patch.object(stability_test, 'test_health', return_value={'test': 'health', 'success': True}), \
             patch.object(stability_test, 'test_sessions_list', return_value={'test': 'sessions_list', 'success': True}), \
             patch.object(stability_test, 'api_post', return_value={'ok': True, 'data': {'id': 'owned'}}), \
             patch.object(stability_test, 'test_chat_stream', return_value={'test': 'chat_stream', 'success': True}) as chat, \
             patch.object(stability_test, 'api_request', return_value={'ok': True}) as cleanup:
            stability_test.run_single_round('http://test', 'token')
            chat.assert_called_once_with('http://test', 'token', 'owned')
            self.assertEqual(cleanup.call_args.kwargs['method'], 'DELETE')

    def test_stability_latency_failure_cannot_exit_success(self):
        rows = [{'test': 'health', 'success': True, 'latency_ms': 1},
                {'test': 'chat_stream', 'success': True, 'latency_ms': 4000}]
        summary = stability_test.summarize(rows)
        self.assertTrue(summary['pass_target_95'])
        self.assertFalse(summary['pass_target_latency'])
        self.assertFalse(summary['pass'])
        with patch.object(sys, 'argv', ['stability', '--token', 'token', '--concurrent', '1', '--rounds', '1']), \
             patch.object(stability_test, 'api_get', return_value={'ok': True}), \
             patch.object(stability_test, 'run_single_round', return_value=rows), \
             patch.object(stability_test, 'write_report', return_value='unused'):
            self.assertEqual(stability_test.main(), 1)

    def test_e2e_cleanup_failure_fails_scenario_and_snapshot_uses_details(self):
        paths = []
        def serve(request):
            paths.append(request.url.path)
            if request.url.path == '/api/health/details':
                return httpx.Response(200, json={'local_only': True, 'local': {'default_model': 'test'}, 'rag': {}})
            if request.method == 'DELETE':
                return httpx.Response(500)
            if request.url.path == '/api/sessions':
                return httpx.Response(200, json={'id': 'owned'})
            return httpx.Response(200, text='data: {"type":"message","content":"ok"}\n\ndata: {"type":"done"}\n\n')
        case = {'turns': [{'content': 'q', 'expect': {'required': ['ok']}}]}
        with httpx.Client(base_url='http://test', transport=httpx.MockTransport(serve)) as client:
            report = system_eval.evaluate(client, [case], '.')
        self.assertEqual(paths[0], '/api/health/details')
        self.assertEqual(report['passed'], 0)
        self.assertIn('cleanup_error', report['results'][0])
        self.assertEqual(report['runtime']['default_model'], 'test')

    def test_e2e_rejects_liveness_payload_as_runtime_snapshot(self):
        with httpx.Client(base_url='http://test', transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={'status': 'ok'}))) as client:
            with self.assertRaises(ValueError):
                system_eval.evaluate(client, [], '.')


if __name__ == '__main__':
    unittest.main()
