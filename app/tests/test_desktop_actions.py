"""Check the MCP tools against the real desktop render loop and a disposable project."""

import asyncio
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError

import pytest

from cyshaderforge.jobs import CyToolError
from cyshaderforge.mcp_access import AccessProfile
from cyshaderforge.project import ROOT
from cyshaderforge.tool_cli import remote_request


@pytest.mark.skipif(os.getenv('CYSF_DESKTOP_TEST') != '1', reason='Requires the installed Windows desktop runtime')
@pytest.mark.parametrize('profile', [None, AccessProfile.PROTECTED], ids=['default-free', 'protected'])
def test_live_mcp_navigates_and_edits_the_real_desktop(tmp_path, monkeypatch, profile):
    project_dir = tmp_path / 'demo'
    shutil.copytree(ROOT / 'app/demo', project_dir)
    project = project_dir / 'project.cysf.json'
    source = project_dir / 'shaders/original.hlsl'
    original = source.read_text(encoding='utf-8')
    with socket.socket() as socket_server:
        socket_server.bind(('127.0.0.1', 0))
        port = socket_server.getsockname()[1]
    monkeypatch.delenv('CYSF_MCP_TOKEN', raising=False)
    monkeypatch.delenv('CYSF_MCP_PROFILE', raising=False)
    monkeypatch.delenv('CYTOOLS_TOKEN', raising=False)
    monkeypatch.delenv('CYSF_CLIENT_TOKEN', raising=False)
    monkeypatch.delenv('CYSF_MCP_CLIENT_TOKEN', raising=False)
    token = secrets.token_urlsafe(32) if profile else ''
    endpoint = f'http://127.0.0.1:{port}/v1'

    def invoke(name, **arguments):
        return remote_request(endpoint, {'method': 'invoke', 'name': name, 'arguments': arguments}, timeout=8)

    with (tmp_path / 'desktop-process.log').open('wb') as log:
        child_env = os.environ.copy()
        opts = []
        if profile:
            child_env['CYSF_MCP_TOKEN'] = token
            opts = ['--mcp-profile', profile]
        process = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / 'app/desktop.py'),
                '--project',
                str(project),
                '--data-dir',
                str(tmp_path / 'jobs'),
                '--mcp-port',
                str(port),
                '--tab',
                '12',
                *opts,
            ],
            env=child_env,
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 15
            while True:
                assert process.poll() is None, 'Desktop exited before accepting calls'
                try:
                    state = invoke('desktop_state')
                    assert not profile, 'Protected accepted a call without credentials'
                    break
                except CyToolError as error:
                    assert profile and error.code == 'AuthenticationRequired'
                    monkeypatch.setenv('CYSF_MCP_TOKEN', token)
                    state = invoke('desktop_state')
                    break
                except URLError:
                    assert time.monotonic() < deadline
                    time.sleep(0.05)
            assert state['documents']['project'] == str(project)
            assert invoke('desktop_focus', view='options')['view'] == 'options'
            deadline = time.monotonic() + 5
            while invoke('desktop_state')['view'] != 'options':
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert invoke('desktop_preferences', theme='navy', language='fr')['theme'] == 'navy'
            assert invoke('desktop_state')['preferences']['lang'] == 'fr'
            assert invoke('desktop_update', fields={'conditions': 'MCP desktop test', 'adapter': 0})['updated']
            cfg = tmp_path / 'generation.json'
            invoke('desktop_configuration', action='save', path=str(cfg))
            assert json.loads(cfg.read_text())['conditions'] == 'MCP desktop test'
            invoke('desktop_open', document='project', path=str(project))
            state = invoke('desktop_state')
            hlsl = original + '\n// Saved through the live MCP desktop action\n'
            edited = invoke('desktop_project_draft', source=hlsl, revision=state['revision'])
            assert invoke('desktop_read', section='source')['value'] == hlsl
            assert source.read_text(encoding='utf-8') == original
            with pytest.raises(CyToolError) as conflict:
                invoke('desktop_save_project', revision=state['revision'])
            assert conflict.value.code == 'Conflict'
            invoke('desktop_save_project', revision=edited['revision'])
            assert source.read_text(encoding='utf-8') == hlsl
            deadline = time.monotonic() + 5
            while True:
                jobs = invoke('desktop_list_jobs')['jobs']
                if jobs and jobs[0]['state'] == 'Completed':
                    break
                assert time.monotonic() < deadline
                time.sleep(0.05)
            job = invoke('desktop_run', operation='functions_query', arguments={'query': 'main'})
            assert invoke('desktop_state')['job'] == job['jobId']
            assert any(row['jobId'] == job['jobId'] for row in invoke('desktop_list_jobs')['jobs'])

            async def verify_mcp():
                import httpx
                from mcp import ClientSession
                from mcp.client.streamable_http import streamable_http_client

                address = f'http://127.0.0.1:{port}'
                url = f'{address}/mcp'
                async with httpx.AsyncClient() as unauthenticated:
                    response = await unauthenticated.get(f'{address}/.well-known/cymcp')
                    assert response.status_code == 200
                    announcement = response.json()
                    assert announcement['path'] == '/mcp' and announcement['requiresToken'] is bool(profile)
                    if profile:
                        response = await unauthenticated.post(url, json={})
                        assert response.status_code == 401
                async with (
                    httpx.AsyncClient(headers={'Authorization': 'Bearer ' + token} if token else {}) as http,
                    streamable_http_client(url, http_client=http) as (read, write, _),
                    ClientSession(read, write) as client,
                ):
                    server_info = (await client.initialize()).serverInfo
                    assert (server_info.name, server_info.version) == (announcement['name'], announcement['version'])
                    names = {row.name for row in (await client.list_tools()).tools}
                    assert {'desktop_focus', 'desktop_state', 'desktop_run'} <= names
                    denied = await client.call_tool('desktop_update', {'fields': {'adapter': -1}})
                    assert denied.isError
                    updated = await client.call_tool('desktop_update', {'fields': {'conditions': 'Edited via MCP'}})
                    assert updated.structuredContent == {'updated': ['conditions']}
                    current = await client.call_tool('desktop_state', {})
                    assert current.structuredContent['fields']['conditions'] == 'Edited via MCP'
                    changed = await client.call_tool('desktop_focus', {'view': 'functions'})
                    assert changed.structuredContent == {'view': 'functions'}
                    deadline = time.monotonic() + 5
                    while True:
                        opened = await client.call_tool('desktop_state', {})
                        if opened.structuredContent['view'] == 'functions':
                            break
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.05)

            asyncio.run(verify_mcp())
        finally:
            process.terminate()
            process.wait(timeout=10)


@pytest.mark.skipif(not os.getenv('CYSF_UNREAL_RELAY'), reason='Requires the locally built CyUEMCPSDK relay')
def test_unreal_configuration_uses_the_native_editor_relay(tmp_path):
    from pathlib import Path
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from cyshaderforge.chat import unreal_editor_server
    from cyshaderforge.tool import create_runtime

    with create_runtime(tmp_path / 'peer') as peer:
        owner = peer.authenticate(peer.create_client('Editor transport fixture', ['read-only'])['token'])
        token = secrets.token_urlsafe(32)
        port = peer.native().listen(owner, token, 0, profile=AccessProfile.PROTECTED)
        connection = tmp_path / 'editor.connection.json'
        connection.write_text(json.dumps({'url': f'http://127.0.0.1:{port}/mcp', 'token': token}), encoding='utf-8')
        config = tmp_path / 'editor.mcp.json'
        config.write_text(
            json.dumps(
                {
                    'mcpServers': {
                        'CyUEMCP': {
                            'command': str(Path(os.environ['CYSF_UNREAL_RELAY']).resolve()),
                            'args': ['--editor', str(connection)],
                        }
                    }
                }
            ),
            encoding='utf-8',
        )
        remote = unreal_editor_server(config)
        assert remote['discover'] and remote['prefix'] == 'editor'

        async def verify_relay():
            server = StdioServerParameters(command=remote['command'], args=remote['args'])
            async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
                assert (await client.initialize()).serverInfo.name == 'Cy Unreal MCP'
                assert 'workspace_context' in {tool.name for tool in (await client.list_tools()).tools}
                response = await client.call_tool('workspace_context', {})
                assert not response.isError
                assert response.structuredContent == {'mode': 'headless'}

        asyncio.run(verify_relay())
