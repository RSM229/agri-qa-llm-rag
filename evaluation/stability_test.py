"""Authenticated stability evaluation, including completed SSE and session cleanup.

Provide a dedicated test account token with --token or EVAL_TOKEN.
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen

from evaluation.common import write_report, format_latency


def api_request(base_url, path, token='', data=None, method='GET'):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    request = Request(base_url.rstrip('/') + path,
                      data=json.dumps(data).encode('utf-8') if data is not None else None,
                      headers=headers, method=method)
    try:
        with urlopen(request, timeout=600 if path == '/api/chat/stream' else 30) as response:
            body = response.read().decode('utf-8')
            if path == '/api/chat/stream':
                done, text = False, ''
                for line in body.splitlines():
                    if not line.startswith('data:'):
                        continue
                    event = json.loads(line[5:].strip())
                    if event.get('type') == 'error':
                        raise ValueError('SSE business error')
                    if done:
                        raise ValueError('Unexpected data after completion')
                    if event.get('type') == 'done':
                        done = True
                    elif event.get('type') == 'message':
                        text += event.get('content', '')
                if not done or not text.strip():
                    raise ValueError('SSE response did not complete with content')
                payload = {'done': True}
            else:
                payload = json.loads(body) if body.strip() else {}
            return {'ok': True, 'status': response.status, 'data': payload}
    except Exception as exc:
        return {'ok': False, 'status': getattr(exc, 'code', 0), 'error': str(exc)}


def api_get(base_url, path, token=''):
    return api_request(base_url, path, token)


def api_post(base_url, path, data, token=''):
    return api_request(base_url, path, token, data, 'POST')


def measured(name, operation):
    started = time.perf_counter()
    result = operation()
    return {'test': name, 'success': result['ok'],
            'latency_ms': round((time.perf_counter() - started) * 1000, 1),
            **({'error': result.get('error', 'request failed')} if not result['ok'] else {})}


def test_health(base_url):
    return measured('health', lambda: api_get(base_url, '/api/health'))


def test_sessions_list(base_url, token):
    return measured('sessions_list', lambda: api_get(base_url, '/api/sessions', token))


def test_chat_stream(base_url, token, session_id):
    return measured('chat_stream', lambda: api_post(base_url, '/api/chat/stream', {
        'session_id': session_id, 'content': '你好，请简单介绍一下自己'}, token))


def run_single_round(base_url, token, session_id=''):
    results = [test_health(base_url), test_sessions_list(base_url, token)]
    # Each concurrent worker owns a session, avoiding generation-lease conflicts.
    created = api_post(base_url, '/api/sessions', {'title': '稳定性评测', 'session_type': 'chat'}, token)
    owned_id = created.get('data', {}).get('id') if created['ok'] else None
    if not owned_id:
        results.append({'test': 'chat_stream', 'success': False, 'latency_ms': 0,
                        'error': created.get('error', 'Session creation failed')})
        return results
    try:
        results.append(test_chat_stream(base_url, token, owned_id))
    finally:
        results.append(measured('cleanup', lambda: api_request(
            base_url, f'/api/sessions/{owned_id}', token, method='DELETE')))
    return results


def summarize(results):
    per_test = {}
    for row in results:
        stats = per_test.setdefault(row['test'], {'total': 0, 'success': 0, 'latency_sum': 0})
        stats['total'] += 1
        stats['success'] += int(row['success'])
        stats['latency_sum'] += row.get('latency_ms', 0)
    for stats in per_test.values():
        stats['success_rate'] = round(stats['success'] / stats['total'] * 100, 2)
        stats['avg_latency_ms'] = round(stats.pop('latency_sum') / stats['total'], 1)
    count = len(results)
    rate = sum(row['success'] for row in results) / count * 100 if count else 0
    average = sum(row.get('latency_ms', 0) for row in results) / count if count else None
    latency_pass = bool(count) and all(s['avg_latency_ms'] <= 3000 for s in per_test.values())
    cleanup_pass = all(row['success'] for row in results if row['test'] == 'cleanup')
    return {'total_requests': count, 'successful_requests': sum(row['success'] for row in results),
            'success_rate': round(rate, 2), 'avg_latency_ms': average,
            'avg_latency': format_latency(average / 1000) if average is not None else '-',
            'pass_target_95': bool(count) and rate >= 95, 'pass_target_latency': latency_pass,
            'cleanup_pass': cleanup_pass, 'per_test': per_test,
            'pass': bool(count) and rate >= 95 and latency_pass and cleanup_pass}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8080')
    parser.add_argument('--token', default=os.environ.get('EVAL_TOKEN', ''))
    parser.add_argument('--concurrent', type=int, default=5)
    parser.add_argument('--rounds', type=int, default=20)
    parser.add_argument('--report-dir', default=os.path.join(os.path.dirname(__file__), 'reports'))
    args = parser.parse_args()
    if not args.token or args.concurrent < 1 or args.rounds < 1:
        parser.error('需要测试账号令牌，且 concurrent/rounds 必须为正数')
    identity = api_get(args.base_url, '/api/auth/me', args.token)
    if not identity['ok']:
        print('[stability] 测试账号认证失败')
        return 1
    results = []
    started = time.perf_counter()
    for _ in range(args.rounds):
        with ThreadPoolExecutor(max_workers=args.concurrent) as pool:
            futures = [pool.submit(run_single_round, args.base_url, args.token) for _ in range(args.concurrent)]
            for future in as_completed(futures):
                try:
                    results.extend(future.result())
                except Exception as exc:
                    results.append({'test': 'worker', 'success': False, 'latency_ms': 0, 'error': str(exc)})
    report = dict(summarize(results), module='stability', concurrent=args.concurrent,
                  rounds=args.rounds, elapsed_s=round(time.perf_counter() - started, 2), results=results)
    print(write_report(report, args.report_dir, 'stability_report'))
    return 0 if report['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
