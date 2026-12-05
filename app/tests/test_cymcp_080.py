"""Real application bridge coverage, reusable with either compiled SDK variant."""

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest
from cyshaderforge.cymcp import InsightSession, catalogue, documentation, sdk_version, settings
from cyshaderforge.jobs import CyToolError
from cyshaderforge.project import ROOT
from cyshaderforge.tool import create_runtime
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client


@pytest.fixture(params=[False, True], ids=['gateway', 'code-mode'])
def bridge(tmp_path, monkeypatch, request):
    enabled = request.param
    if enabled and not sdk_version()['code_mode']:
        pytest.skip('This binary deliberately excludes Code Mode')
    monkeypatch.setenv('CYSF_MCP_CODE_MODE', str(int(enabled)))
    monkeypatch.setenv('CYSF_MCP_DOCUMENTATION', '1')
    monkeypatch.setenv('CYSF_MCP_PAGE_SIZE', '3')
    monkeypatch.setenv('CYSF_MCP_DEFERRED_TOOLS', '1')
    with create_runtime(tmp_path / 'jobs') as runtime:
        actor = runtime.authenticate(runtime.create_client('Owner')['token'])
        native = runtime.native()
        native.attach('owner', actor)
        native.attach('other', runtime.authenticate(runtime.create_client('Other')['token']))
        yield native, actor, enabled


def call(bridge, name, args=None, role='owner'):
    return bridge.request(dict(method='invoke', name=name, arguments=args or {}), role)


def test_release_defaults_enable_code_mode_and_lazy_documentation(tmp_path, monkeypatch):
    monkeypatch.delenv('CYSF_MCP_CODE_MODE', raising=False)
    monkeypatch.delenv('CYSF_MCP_DOCUMENTATION', raising=False)
    with create_runtime(tmp_path / 'defaults') as runtime:
        options = settings(runtime)
        assert options['code_mode'] is True
        assert {row['kind'] for row in options['documentation']} == {'ai', 'app'}
        assert all('path' in row and 'content' not in row for row in options['documents'])


def pages(bridge, name, args, key):
    output = []
    while True:
        page = call(bridge, name, args)
        output.extend(page[key])
        if 'nextCursor' not in page:
            return output
        args = dict(args, cursor=page['nextCursor'])


def test_discovery_covers_every_api_and_loads_schema_on_demand(bridge):
    native, actor, enabled = bridge
    expected = {row['discovery_name'] for row in catalogue(native.runtime)}
    rows = pages(native, 'cy_tools_search', {}, 'tools')
    assert {row['name'] for row in rows} == expected
    assert all('inputSchema' not in row and row['description'] for row in rows)
    groups = pages(native, 'cy_tools_search', {'view': 'categories'}, 'categories')
    assert sum(group['functions'] for group in groups) == len(expected)
    assert {'functions', 'jobs', 'tasks', 'desktop', 'unreal', 'shader'} <= {g['name'] for g in groups}
    selected = pages(native, 'cy_tools_search', {'category': 'functions', 'query': 'scan'}, 'tools')
    assert selected and all(row['name'].startswith('functions.') for row in selected)
    legacy = pages(native, 'cy_tools_search', {'category': 'functions', 'query': 'functions_scan'}, 'tools')
    assert [row['name'] for row in legacy] == ['functions.scan']
    spec = call(native, 'cy_tools_describe', {'name': 'functions.scan'})
    assert 'sources' in spec['inputSchema']['properties']
    assert call(native, 'cy_tools_call', {'name': 'workspace.context'})['mode'] == 'headless'
    assert call(native, 'workspace_context')['mode'] == 'headless'  # Existing app/CLI name.


def test_grep_pages_retained_mutation_and_preserves_ownership(bridge, tmp_path):
    native, actor, enabled = bridge
    source = tmp_path / 'private.hlsl'
    source.write_text('float PrivateGrepFunction(float x){return x*x;}')
    before = len(native.runtime.list_jobs(actor))
    options = dict(text=':', limit=2, context_lines=1, ignore_case=True)
    first = call(
        native, 'cy_tools_call', dict(name='functions.scan', arguments={'sources': [str(source)]}, grep=options)
    )
    assert first['matches'] and first['matches'][0]['after']
    uri = first['resource']['uri']
    found = list(first['matches'])
    page = first
    while not page['complete']:
        page = call(native, 'cy_resources_grep', dict(options, uri=uri, cursor=page['nextCursor']))
        found.extend(page['matches'])
    assert len(found) > 2
    assert len(native.runtime.list_jobs(actor)) == before + 1
    with pytest.raises(CyToolError) as denied:
        call(native, 'cy_resources_read', {'uri': uri}, role='other')
    assert denied.value.code == 'ResourceNotFound'
    with pytest.raises(CyToolError):
        call(
            native,
            'cy_tools_call',
            dict(name='functions.scan', arguments={'sources': [str(source)]}, grep={'text': ''}),
        )
    assert len(native.runtime.list_jobs(actor)) == before + 1
    # Schema validation and application access policy apply through the gateway too.
    with pytest.raises(CyToolError):
        call(native, 'cy_tools_call', dict(name='functions.scan', arguments={'sources': []}))
    reader = native.runtime.authenticate(native.runtime.create_client('Reader', ['read-only'])['token'])
    native.attach('reader', reader)
    with pytest.raises(CyToolError) as denied:
        call(native, 'cy_tools_call', dict(name='functions.scan', arguments={'sources': [str(source)]}), role='reader')
    assert denied.value.code == 'AccessDenied'


def test_documentation_discovery_and_explicit_read(bridge):
    native, actor, enabled = bridge
    entries = pages(native, 'cy_tools_search', {'view': 'documentation'}, 'documentation')
    assert next(row for row in entries if row['id'] == 'app-manual')['format'] == 'cydoc'
    assert not next(row for row in entries if row['id'] == 'app-manual')['readable']
    guide = next(row for row in entries if row['id'] == 'ai-guide')
    assert guide['readable']
    contents = call(native, 'cy_resources_read', {'uri': guide['uri']})
    assert 'CyShaderForge' in contents['contents'][0]['text']
    assert call(native, 'cy_resources_grep', {'uri': guide['uri'], 'text': 'cy_tools_search'})['matches']


def test_embedded_chain_of_real_application_apis(bridge, tmp_path):
    native, actor, enabled = bridge
    if not enabled:
        with pytest.raises(CyToolError):
            call(native, 'cy_tools_execute', {'code': 'return 1;'})
        return
    source = tmp_path / 'chain.hlsl'
    source.write_text('float ChainFunction(float x){return x*x;}')
    result = call(
        native,
        'cy_tools_execute',
        {
            'code': "const scan = await tools.call('functions.scan', {sources:[input.source]}); "
            "const found = await tools.call('functions.query', {query:'ChainFunction'}); "
            "return {count:scan.report.function_definitions, name:found.groups[0].name, "
            "runtime:[typeof process,typeof require,typeof fetch]};",
            'input': {'source': str(source)},
        },
    )
    assert result == {'calls': 2, 'result': {'count': 1, 'name': 'ChainFunction', 'runtime': ['undefined'] * 3}}


def test_mcp_bootstrap_is_compact_over_http_and_stdio(bridge, tmp_path):
    native, actor, enabled = bridge
    expected = {'cy_tools_search', 'cy_tools_describe', 'cy_tools_call', 'cy_resources_read', 'cy_resources_grep'}
    if enabled:
        expected.add('cy_tools_execute')

    async def verify(client):
        await client.initialize()
        listing = (await client.list_tools()).tools
        assert {tool.name for tool in listing} == expected
        assert 'cysf://guide' not in json.dumps([row.model_dump() for row in listing])
        group = await client.call_tool('cy_tools_search', {'view': 'categories'})
        assert not group.isError and group.structuredContent['total_functions'] > 100
        result = await client.call_tool('cy_tools_call', {'name': 'workspace.context'})
        assert not result.isError and result.structuredContent['mode'] == 'headless'

    async def exercise():
        port = native.listen(actor, '', 0)
        async with httpx.AsyncClient() as http:
            async with streamable_http_client(f'http://127.0.0.1:{port}/mcp', http_client=http) as (read, write, _):
                async with ClientSession(read, write) as client:
                    await verify(client)
        env = {key: value for key, value in os.environ.items() if key.startswith('CYSF_')}
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'stdio'), 'mcp'],
            env=env,
            cwd=str(ROOT),
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await verify(client)

    asyncio.run(exercise())


def test_documentation_configuration_is_lazy_and_accepts_other_formats(tmp_path, monkeypatch):
    monkeypatch.setenv('CYSF_MCP_DOCUMENTATION', '1')
    document = tmp_path / 'guide.md'
    document.write_text('Private guide contents')
    index = tmp_path / 'index.json'
    index.write_text(
        json.dumps(
            [
                dict(
                    id='custom',
                    title='Custom guide',
                    uri='cysf://custom/guide',
                    kind='ai',
                    format='custom',
                    resource={'path': document.name},
                ),
                dict(id='pdf', title='PDF', uri='https://example.invalid/manual.pdf', format='pdf'),
                dict(id='openapi', title='OpenAPI', uri='https://example.invalid/openapi.json', format='openapi'),
            ]
        )
    )
    monkeypatch.setenv('CYSF_MCP_DOCUMENTATION_INDEX', str(index))
    original = Path.read_text

    def read(path, *args, **kwargs):
        assert path != document, 'Body must not be loaded with metadata'
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)
    entries, resources = documentation()
    assert {entry['format'] for entry in entries} == {'custom', 'pdf', 'openapi'}
    assert next(row for row in resources if row['uri'] == 'cysf://custom/guide')['path'] == str(document)
    monkeypatch.setenv('CYSF_MCP_DOCUMENTATION', '0')
    assert documentation()[0] == []


def test_without_compiled_code_mode_fails_explicitly(tmp_path, monkeypatch):
    if sdk_version()['code_mode']:
        pytest.skip('Requires the build without the optional module')
    monkeypatch.setenv('CYSF_MCP_CODE_MODE', '1')
    before = InsightSession.users
    with create_runtime(tmp_path) as runtime, pytest.raises(CyToolError, match='CYMCP_BUILD_CODE_MODE=ON'):
        runtime.native()
    assert InsightSession.users == before


def test_one_application_trace_session_and_no_private_payloads(tmp_path, monkeypatch):
    capabilities = sdk_version()
    if not capabilities['insight']:
        pytest.skip('Instrumentation intentionally disabled in this binary')
    capture = tmp_path / 'application.cytrace'
    source = tmp_path / 'ConfidentialShaderArgument.hlsl'
    source.write_text('float ConfidentialShaderResult(float x){return x*x;}')
    index = tmp_path / 'index.json'
    index.write_text(
        json.dumps(
            [
                dict(
                    id='private-link',
                    title='Guide',
                    kind='ai',
                    format='markdown',
                    uri='cysf://ConfidentialDocumentationLink/guide',
                )
            ]
        )
    )
    monkeypatch.setenv('CYSF_TRACE_FILE', str(capture))
    monkeypatch.setenv('CYSF_MCP_DOCUMENTATION', '1')
    monkeypatch.setenv('CYSF_MCP_DOCUMENTATION_INDEX', str(index))
    monkeypatch.setenv('CYSF_MCP_CODE_MODE', str(int(capabilities['code_mode'])))
    baseline = InsightSession.users
    with create_runtime(tmp_path / 'first') as first:
        native = first.native()
        handle = InsightSession.handle.value
        assert handle and InsightSession.users == baseline + 1
        with create_runtime(tmp_path / 'second') as second:
            second.native()
            assert InsightSession.handle.value == handle and InsightSession.users == baseline + 2
        assert InsightSession.handle.value == handle
        actor = first.authenticate(first.create_client()['token'])
        native.attach('owner', actor)
        call(native, 'cy_tools_call', {'name': 'functions.scan', 'arguments': {'sources': [str(source)]}})
        call(native, 'cy_tools_search', {'view': 'documentation'})
        if capabilities['code_mode']:
            output = call(native, 'cy_tools_execute', {'code': "return 'ConfidentialScriptResult';"})
            assert output['result'] == 'ConfidentialScriptResult'
    assert InsightSession.users == baseline and not InsightSession.handle
    raw = capture.read_bytes()
    assert b'CyShaderForge/Bridge/Open' in raw
    assert b'CyShaderForge/Host/Call' in raw
    assert all(
        value not in raw
        for value in (
            b'ConfidentialShaderArgument',
            b'ConfidentialShaderResult',
            b'ConfidentialDocumentationLink',
            b'ConfidentialScriptResult',
            str(source).encode(),
        )
    )
