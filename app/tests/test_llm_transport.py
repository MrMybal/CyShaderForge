"""A deterministic local HTTP stub validates transport; this is not LLM inference."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
from pathlib import Path
import sys
from cyshaderforge.process_worker import ProcessWorker
from cyshaderforge.project import ROOT
from test_runtime import Context


def test_compatible_http_transport_preserves_model_and_source(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert self.path == '/v1/chat/completions' and body['model'] == 'transport-test'
            response = {
                'model': 'transport-test',
                'choices': [
                    {'message': {'content': json.dumps({'source': '// fixture', 'changes': 'transport fixture'})}}
                ],
            }
            raw = json.dumps(response).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        worker = ProcessWorker([sys.executable, str(ROOT / 'app/cyshaderforge/llm_worker.py')], idle_timeout=10)
        response = worker.run(
            Context(tmp_path),
            {
                'url': f'http://127.0.0.1:{server.server_port}/v1',
                'model': 'transport-test',
                'max_tokens': 128,
                'timeout': 5,
                'prompt': {'test': True},
            },
        )
        assert response['proposal']['source'] == '// fixture' and response['model'] == 'transport-test'
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
