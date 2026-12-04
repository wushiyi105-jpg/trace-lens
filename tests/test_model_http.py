import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from trace_lens.adapters.model import HttpModel
from trace_lens.domain.errors import ModelError


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get('Content-Length', '0'))
        body = json.loads(self.rfile.read(length) or b'{}')
        self.server.requests.append({'path': self.path, 'auth': self.headers.get('Authorization'), 'body': body})
        if self.server.mode == 'redirect':
            self.send_response(302)
            self.send_header('Location', '/elsewhere')
            self.end_headers()
            return
        if self.server.mode == 'bad_json':
            content = '[1]'
        elif self.server.mode == 'plan':
            content = '{"action":"finish","args":{},"reason":"done"}'
        else:
            content = json.dumps({'summary': 'ok', 'items': [{
                'title': 'finding', 'body': 'body', 'refs': ['event-root'], 'status': 'needs_review',
            }], 'unknowns': []})
        payload = json.dumps({'choices': [{'message': {'content': content}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        return


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    httpd.mode = 'plan'
    httpd.requests = []
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        thread.join(timeout=5)


def config(server):
    return {'base_url': f'http://127.0.0.1:{server.server_port}/v1', 'model': 'mock', 'key': 'sk-test'}


def test_http_model_uses_real_adapter_and_auth_header(server):
    result = HttpModel().call('plan', {'instruction': 'observe'}, config(server))
    assert result['action'] == 'finish'
    request = server.requests[0]
    assert request['path'] == '/v1/chat/completions'
    assert request['auth'] == 'Bearer sk-test'
    assert request['body']['model'] == 'mock'
    assert 'Capability: plan.' in request['body']['messages'][0]['content']


def test_http_model_report_schema_and_code_fence(server):
    server.mode = 'report'
    result = HttpModel().call('judge', {'instruction': 'judge'}, config(server))
    assert result['items'][0]['refs'] == ['event-root']


def test_http_model_rejects_redirect(server):
    server.mode = 'redirect'
    with pytest.raises(ModelError, match='HTTP 302'):
        HttpModel().call('plan', {'instruction': 'x'}, config(server))


def test_http_model_rejects_non_object(server):
    server.mode = 'bad_json'
    with pytest.raises(ModelError, match='JSON 对象'):
        HttpModel().call('judge', {'instruction': 'x'}, config(server))
