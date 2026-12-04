"""Deterministic OpenAI-compatible endpoint for CI and local UI evidence.

It is intentionally not a language model. It implements the protocol used by
TraceLens' real HttpModel adapter, including the `Capability: plan.` marker.
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/health':
            body = json.dumps({'status': 'ok', 'calls': self.server.calls}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def do_POST(self):
        if self.path != '/v1/chat/completions':
            self.send_error(404)
            return
        length = int(self.headers.get('Content-Length', '0'))
        payload = json.loads(self.rfile.read(length) or b'{}')
        with LOCK:
            self.server.calls += 1
            entry = {'seq': self.server.calls,
                     'headers': {k.lower(): v for k, v in self.headers.items()},
                     'body': payload}
            with self.server.requests_path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + '\n')
        system = payload.get('messages', [{}])[0].get('content', '')
        user = payload.get('messages', [{}, {}])[-1].get('content', '{}')
        try:
            context = json.loads(user)
        except ValueError:
            context = {}
        if 'Capability: plan.' in system:
            if context.get('observations'):
                content = json.dumps({'action': 'finish', 'args': {}, 'reason': '已取得记录层证据'})
            else:
                content = json.dumps({'action': 'inspect_run', 'args': {}, 'reason': '先读取确认范围内的事件'})
        elif 'Capability: evaluate.' in system:
            content = 'mock evaluation output'
        else:
            evidence = [x['id'] for x in context.get('evidence', []) if x.get('id')][:2]
            content = json.dumps({
                'summary': '记录层证据显示存在失败、重试或未闭合事件；根因仍需进一步验证。',
                'items': [{
                    'title': '先核对失败与未闭合事件',
                    'body': '按事件 id 回到时间线和原始记录，确认错误发生的步骤与重试结果；不要把回放当成真实重跑。',
                    'refs': evidence,
                    'status': 'needs_review',
                }],
                'unknowns': ['未执行真实外部工具重放', '未验证生产环境根因'],
            }, ensure_ascii=False)
        body = json.dumps({'choices': [{'message': {'content': content}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


def main():
    port = int(os.environ.get('MOCK_MODEL_PORT', '8766'))
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.calls = 0
    server.requests_path = Path(os.environ.get('MOCK_REQUESTS', ROOT / 'artifacts' / 'mock-requests.jsonl'))
    server.requests_path.parent.mkdir(parents=True, exist_ok=True)
    server.requests_path.write_text('', encoding='utf-8')
    print(f'mock model listening on http://127.0.0.1:{port}/v1', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
