"""End-to-end checks for the native SDK bridge with real CPU application operations."""

import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from cyshaderforge.chat import Conversation
from cyshaderforge.cli import main
from cyshaderforge.cymcp import sdk_version
from cyshaderforge.mcp_access import AccessProfile, save_profile, select_profile
from cyshaderforge.project import ROOT
from cyshaderforge.tool import create_runtime
from cyshaderforge.tool_protocol import invoke_legacy
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client


def pump(chat, until, *, timeout=12):
    deadline = time.monotonic() + timeout
    while not until():
        assert time.monotonic() < deadline, chat.error
        chat.poll()
        time.sleep(0.01)


def test_runtime_reopens_existing_jobs_and_preserves_sharing(tmp_path):
    token = 'old-client-token'
    root = tmp_path / 'existing'
    root.mkdir()
    previous = {
        'jobId': 'finished-job',
        'clientId': 'old-writer',
        'sessionId': 'old-session',
        'state': 'Completed',
        'visibility': 'Global',
        'sharedWith': [],
        'progress': {'percent': 100},
        'outputs': {'mode': 'headless'},
        'operationId': 'workspace_context',
        'workspace': str(root / 'Workspaces/old-writer/finished-job'),
    }
    interrupted = dict(
        previous,
        jobId='unfinished-job',
        workspace=str(root / 'Workspaces/old-writer/unfinished-job'),
        state='Running',
        visibility='Owner',
        outputs=None,
    )
    with sqlite3.connect(root / 'state.sqlite3') as db:
        db.execute('CREATE TABLE records(kind TEXT, id TEXT, value TEXT, PRIMARY KEY(kind,id))')
        db.executemany(
            'INSERT INTO records VALUES (?, ?, ?)',
            [
                ('settings', 'identity', json.dumps({'toolId': 'cy.shaderforge', 'protocolVersion': '1.0'})),
                (
                    'clients',
                    'old-writer',
                    json.dumps(
                        {
                            'clientId': 'old-writer',
                            'name': 'Existing user',
                            'permissions': [],
                            'tokenHash': hashlib.sha256(token.encode()).hexdigest(),
                        }
                    ),
                ),
                ('jobs', previous['jobId'], json.dumps(previous)),
                ('jobs', interrupted['jobId'], json.dumps(interrupted)),
            ],
        )
    db.close()
    with create_runtime(root) as runtime:
        actor = runtime.authenticate(token)
        other = runtime.authenticate(runtime.create_client()['token'])
        assert runtime.get_job(other, previous['jobId']) == previous
        assert runtime.get_job(actor, interrupted['jobId'])['error']['code'] == 'Interrupted'
        assert not runtime.queue
        event = invoke_legacy(runtime, actor, 'GetEvents', {})['events'][0]
        assert event['type'] == 'JobFailed' and event['sessionId'] == 'old-session'


def test_native_cli_and_connected_mcp_enforce_client_permissions(tmp_path, capsys, monkeypatch):
    root = tmp_path / 'jobs'
    source = tmp_path / 'sample.hlsl'
    source.write_text('float CysfIncrement(float x) { return x + 1; }', encoding='utf-8')
    setup = ['--data-dir', str(root)]
    payload = json.dumps({'sources': [str(source)]})
    assert main([*setup, 'describe-operation', 'functions_scan']) == 0
    assert 'sources' in json.loads(capsys.readouterr().out)['inputSchema']['properties']
    assert main([*setup, 'invoke', 'functions_scan', '--params', payload]) == 0
    assert json.loads(capsys.readouterr().out)['report']['function_definitions'] == 1

    async def exercise(port, profile, token):
        address = f'http://127.0.0.1:{port}'
        async with httpx.AsyncClient() as anonymous:
            response = await anonymous.get(f'{address}/.well-known/cymcp')
            assert response.status_code == 200
            assert response.headers['cache-control'] == 'no-store'
            advertisement = response.json()
            assert advertisement == {
                'protocol': 'mcp',
                'path': '/mcp',
                'name': 'CyShaderForge',
                'version': sdk_version()['version'],
                'requiresToken': profile.requires_token,
            }
            legacy = await anonymous.post(
                f'{address}/v1', json={'method': 'invoke', 'name': 'workspace_context', 'arguments': {}}
            )
            assert legacy.status_code == (401 if profile.requires_token else 200)
            if profile.requires_token:
                assert (await anonymous.post(f'{address}/mcp', json={})).status_code == 401
                wrong = {'Authorization': 'Bearer ' + secrets.token_urlsafe(32)}
                assert (await anonymous.post(f'{address}/mcp', json={}, headers=wrong)).status_code == 401
        async with httpx.AsyncClient(headers={'Authorization': 'Bearer ' + token} if token else {}) as http:
            async with streamable_http_client(f'{address}/mcp', http_client=http) as (read, write, _):
                async with ClientSession(read, write) as client:
                    server_info = (await client.initialize()).serverInfo
                    assert (server_info.name, server_info.version) == (advertisement['name'], advertisement['version'])
                    assert 'functions_scan' in {op.name for op in (await client.list_tools()).tools}
                    state = await client.call_tool('workspace_context', {})
                    assert state.structuredContent['project'] == str(source)
                    found = await client.call_tool('functions_query', {'query': 'CysfIncrement'})
                    assert found.structuredContent['groups'][0]['name'] == 'CysfIncrement'
                    scan = await client.call_tool('functions_scan', {'sources': [str(source)]})
                    assert scan.isError == profile.controls_operations
                    if profile.controls_operations:
                        assert 'AccessDenied' in scan.content[0].text
                    else:
                        assert scan.structuredContent['report']['function_definitions'] == 1

    with create_runtime(root) as runtime:
        token = runtime.create_client('Read-only client', ['read-only'])['token']
    monkeypatch.setenv('CYSF_CLIENT_TOKEN', token)
    assert main([*setup, 'invoke', 'functions_scan', '--params', payload]) == 1
    assert json.loads(capsys.readouterr().err)['error']['code'] == 'AccessDenied'
    for profile in AccessProfile:
        with create_runtime(root) as runtime:
            identity = runtime.authenticate(token)
            runtime.publish_desktop_context(project=str(source))
            bearer = secrets.token_urlsafe(32) if profile.requires_token else ''
            port = runtime.native().listen(identity, bearer, 0, profile=profile)
            asyncio.run(exercise(port, profile, bearer))
            if bearer:
                monkeypatch.setenv('CYSF_MCP_TOKEN', bearer)
            else:
                monkeypatch.delenv('CYSF_MCP_TOKEN', raising=False)
            endpoint = f'http://127.0.0.1:{port}/v1'
            assert main(['--connect', endpoint, 'invoke', 'workspace_context']) == 0
            assert json.loads(capsys.readouterr().out)['project'] == str(source)
            status = main(['--connect', endpoint, 'invoke', 'functions_scan', '--params', payload])
            output = capsys.readouterr()
            if profile.controls_operations:
                assert status == 1 and json.loads(output.err)['error']['code'] == 'AccessDenied'
            else:
                assert status == 0 and json.loads(output.out)['report']['function_definitions'] == 1

            async def proxy():
                server = StdioServerParameters(
                    command=sys.executable,
                    args=[str(ROOT / 'app/tool.py'), '--connect', endpoint, 'mcp'],
                    env={**os.environ, 'CYSF_MCP_TOKEN': bearer},
                )
                async with stdio_client(server) as (read, write):
                    async with ClientSession(read, write) as client:
                        await client.initialize()
                        outcome = await client.call_tool('op_workspace_context', {'parameters': {}})
                        assert not outcome.isError, outcome
                        job = outcome.structuredContent['result']['jobId']
                        deadline = time.monotonic() + 5
                        while time.monotonic() < deadline:
                            fetched = await client.call_tool('cy_get_job', {'jobId': job})
                            row = fetched.structuredContent['result']
                            if row['state'] == 'Completed':
                                assert row['outputs']['project'] == str(source)
                                return
                            await asyncio.sleep(0.02)
                        raise AssertionError('Proxy job did not complete')

            if profile is AccessProfile.FREE:
                asyncio.run(proxy())


def test_profile_migration_defaults_to_free_and_preserves_explicit_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv('CYSF_MCP_TOKEN', 'a previous transport credential')
    monkeypatch.delenv('CYSF_MCP_PROFILE', raising=False)
    with create_runtime(tmp_path) as runtime:
        assert select_profile(runtime) is AccessProfile.FREE
        assert select_profile(runtime, legacy_preference='local_controlled') is AccessProfile.LOCAL_CONTROLLED
        save_profile(runtime, AccessProfile.PROTECTED)
    with create_runtime(tmp_path) as runtime:
        assert select_profile(runtime) is AccessProfile.PROTECTED
        assert select_profile(runtime, 'free') is AccessProfile.FREE
        assert select_profile(runtime) is AccessProfile.PROTECTED


def test_native_conversation_streams_calls_tools_cancels_and_restores(tmp_path, monkeypatch):
    source = tmp_path / 'chat.hlsl'
    source.write_text('float FromChat(float x) { return x * 2; }', encoding='utf-8')
    released = threading.Event()
    saw_result = threading.Event()
    monkeypatch.setenv('CYSF_MCP_METRICS', '1')

    class Ollama(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == '/api/tags'
            self.send_json({'models': [{'name': 'fixture', 'model': 'fixture'}]})

        def send_json(self, data):
            payload = json.dumps(data).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            assert self.path == '/api/chat'
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            messages = request['messages']
            last = messages[-1]
            cancel = last['role'] == 'user' and last['content'] == 'Cancel this turn'
            if last['role'] == 'tool':
                output = json.loads(last['content'])
                if 'report' in output:
                    assert output['report']['function_definitions'] == 1
                    saw_result.set()
                    first, last_row = 'Indexed ', {'message': {'content': 'the shader.'}, 'done': True}
                elif 'structuredContent' in output:
                    assert output['structuredContent']['mode'] == 'headless'
                    first, last_row = 'Remote ', {'message': {'content': 'catalogue received.'}, 'done': True}
                elif 'contents' in output:
                    assert json.loads(output['contents'][0]['text']) == {'revision': 0}
                    first, last_row = 'Remote ', {'message': {'content': 'resource received.'}, 'done': True}
                else:
                    assert output['error']['code'] == 'RemoteToolError'
                    first, last_row = 'Remote ', {'message': {'content': 'failure received.'}, 'done': True}
            elif cancel:
                first, last_row = 'A partial response', {'done': True}
            else:
                assert request['model'] == 'fixture'
                assert any(tool['function']['name'] == 'functions_scan' for tool in request['tools'])
                names = {tool['function']['name'] for tool in request['tools']}
                assert {'optimize', 'unreal_override_install', 'unreal_override_rollback', 'desktop_focus'} <= names
                if 'Index this private shader' in last['content']:
                    assert 'float FromChat(float x)' in last['content']
                if last['content'] == 'Read the remote catalogue':
                    name, arguments = 'peer_workspace_context', {}
                elif last['content'] == 'Read the peer revision':
                    name, arguments = 'peer_resources_read', {'uri': 'cysf://workspace/revision'}
                elif last['content'] == 'Ask the peer to inspect a missing experiment':
                    name, arguments = 'peer_inspect', {'experiment': str(tmp_path / 'missing')}
                else:
                    name, arguments = 'functions_scan', {'sources': [str(source)]}
                call = {'function': {'name': name, 'arguments': arguments}}
                first, last_row = 'Reading ', {'message': {'tool_calls': [call]}, 'done': True}
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.end_headers()
            try:
                self.line({'message': {'content': first}, 'done': False})
                released.wait(8) if cancel else time.sleep(0.15)
                self.line(last_row)
            except OSError:
                pass

        def line(self, value):
            self.wfile.write(json.dumps(value).encode() + b'\n')
            self.wfile.flush()

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Ollama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    options = dict(
        provider='ollama',
        endpoint=f'http://127.0.0.1:{server.server_port}',
        model='fixture',
        context_bytes=32 * 1024,
        compact=False,
        remote=[],
        restore=True,
    )
    try:
        with create_runtime(tmp_path / 'peer-jobs') as peer, create_runtime(tmp_path / 'jobs') as runtime:
            peer_actor = peer.authenticate(peer.create_client('Peer', ['read-only'])['token'])
            peer_token = secrets.token_urlsafe(32)
            peer_port = peer.native().listen(peer_actor, peer_token, 0, profile=AccessProfile.PROTECTED)
            options['remote'] = [
                dict(
                    prefix='peer',
                    url=f'http://127.0.0.1:{peer_port}/mcp',
                    token=peer_token,
                    tools={'workspace_context': True, 'inspect': True},
                    resources=['cysf://workspace/revision'],
                    discover=True,
                )
            ]
            actor = runtime.authenticate(runtime.create_client('Chat test')['token'])
            bridge = runtime.native()
            chat = Conversation(bridge, actor, options)
            try:
                chat.connect()
                pump(chat, lambda: chat.future is None, timeout=30)
                assert chat.connected, chat.error
                chat.send('Index this private shader', allow_changes=True, attachment=source)
                pump(chat, lambda: bool(chat.pending))
                assert chat.future
                pump(chat, lambda: chat.future is None)
                assert not chat.error and saw_result.is_set(), chat.error
                assert any(row.get('content') == 'Indexed the shader.' for row in chat.rows)
                assert bridge.invoke(actor, 'functions_query', {'query': 'FromChat'})['groups'][0]['name'] == 'FromChat'
                chat.send('Read the remote catalogue')
                pump(chat, lambda: chat.future is None)
                assert any(row.get('content') == 'Remote catalogue received.' for row in chat.rows), chat.error
                chat.send('Read the peer revision')
                pump(chat, lambda: chat.future is None)
                assert any(row.get('content') == 'Remote resource received.' for row in chat.rows), chat.error
                chat.send('Ask the peer to inspect a missing experiment')
                pump(chat, lambda: chat.future is None)
                assert any(row.get('content') == 'Remote failure received.' for row in chat.rows), chat.error
                chat.send('Cancel this turn')
                pump(chat, lambda: bool(chat.pending))
                chat.cancel()
                released.set()
                pump(chat, lambda: chat.future is None)
                assert chat.error
            finally:
                chat.close()
            restored = Conversation(bridge, actor, options)
            try:
                restored.connect()
                pump(restored, lambda: restored.future is None, timeout=30)
                assert restored.connected, restored.error
                assert any(row.get('content') == 'Indexed the shader.' for row in restored.rows)
            finally:
                restored.close()
        metrics = (tmp_path / 'jobs/metrics.jsonl').read_text(encoding='utf-8')
        assert 'functions_scan' in metrics
        assert all(secret not in metrics for secret in ('FromChat', str(source), 'Index this private shader'))
    finally:
        released.set()
        server.shutdown()
        server.server_close()
        thread.join()


def test_mcp_retrieves_large_results_in_chunks_and_updates_revision(tmp_path, monkeypatch):
    monkeypatch.setenv('CYSF_MCP_INLINE_BYTES', '100')
    monkeypatch.setenv('CYSF_MCP_CHUNK_BYTES', '1024')
    monkeypatch.setenv('CYSF_MCP_SPOOL', '1')
    monkeypatch.setenv('CYSF_MCP_SPOOL_THRESHOLD', '256')
    monkeypatch.setenv('CYSF_MCP_RESULT_TTL_MS', '5000')
    source = tmp_path / 'revision.hlsl'
    source.write_text('float RefreshIndex(float x) { return x + 1; }', encoding='utf-8')
    bearer = secrets.token_urlsafe(32)

    async def exercise(port, root):
        async with httpx.AsyncClient(headers={'Authorization': 'Bearer ' + bearer}) as http:
            async with streamable_http_client(f'http://127.0.0.1:{port}/mcp', http_client=http) as (read, write, _):
                async with ClientSession(read, write) as client:
                    await client.initialize()

                    async def call(tool, **args):
                        result = await client.call_tool(tool, args)
                        assert not result.isError, result
                        return result.structuredContent

                    async def fetch(uri):
                        return await call('cy_resources_read', uri=uri)

                    uri = 'cysf://workspace/revision'
                    previous = json.loads((await fetch(uri))['contents'][0]['text'])['revision']
                    await call('functions_scan', sources=[str(source)])
                    current = json.loads((await fetch(uri))['contents'][0]['text'])['revision']
                    assert current > previous
                    assert (await call('cy_resources_grep', text='shader'))['matches']
                    reference = (await call('cy_tools_call', name='unreal.workloads'))['resource']
                    assert reference['chunked']
                    assert any(path.is_file() for path in (root / 'mcp-spool').rglob('*'))
                    manifest = json.loads((await fetch(reference['uri']))['contents'][0]['text'])
                    cursor, chunks = manifest['firstUri'], []
                    while cursor:
                        page = await fetch(cursor)
                        chunks.append(page['contents'][0]['text'])
                        cursor = page['_meta']['com.cymcp/chunk'].get('nextUri')
                    payload = ''.join(chunks)
                    assert len(payload.encode('utf-8')) == manifest['size']
                    assert json.loads(payload) == await call('unreal_workloads')
                    job_count = len((await call('cy_list_jobs'))['result'])
                    await asyncio.sleep(5.05)
                    expired = await client.call_tool('cy_resources_read', {'uri': reference['uri']})
                    assert expired.isError and 'ResourceNotFound' in expired.content[0].text
                    assert len((await call('cy_list_jobs'))['result']) == job_count

    with create_runtime(tmp_path / 'jobs') as runtime:
        actor = runtime.authenticate(runtime.create_client('Resources test')['token'])
        port = runtime.native().listen(actor, bearer, 0, profile=AccessProfile.PROTECTED)
        asyncio.run(exercise(port, runtime.root))
