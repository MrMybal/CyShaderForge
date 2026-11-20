"""Terminal entry points for local and connected CyShaderForge operations."""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .cymcp import Bridge, encode, sdk_version
from .identity import local_actor
from .jobs import TERMINAL, CyToolError
from .mcp_access import AccessProfile, save_profile, select_profile
from .tool import create_runtime
from .tool_protocol import dispatch_legacy, invoke_legacy


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def print_json(value, *, stream=None):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2), file=stream or sys.stdout)


def params(options):
    source = Path(options.params_file).read_text(encoding='utf-8-sig') if options.params_file else options.params
    return json.loads(source)


def credentials(*, required=False):
    token = os.getenv('CYSF_MCP_TOKEN') or os.getenv('CYTOOLS_TOKEN') or ''
    if required and not token:
        raise CyToolError('AuthenticationRequired', 'Set CYSF_MCP_TOKEN for the selected listener')
    return token


def listen_local(runtime, port, profile, actor=None):
    token = credentials(required=True) if profile.requires_token else ''
    selected = os.getenv('CYSF_MCP_CLIENT_TOKEN') if profile.controls_operations else None
    if selected:
        actor = runtime.authenticate(selected)
    elif actor is None:
        actor = local_actor(runtime, use_environment=profile.controls_operations or bool(os.getenv('CYSF_CLIENT_TOKEN')))
    return runtime.native().listen(actor, token, port, profile=profile)


def remote_request(endpoint, data, *, timeout=3600):
    url = urlsplit(endpoint)
    if url.scheme != 'http' or url.hostname not in ('127.0.0.1', 'localhost') or url.username or url.password:
        raise CyToolError('InvalidParameters', 'Choose a loopback HTTP /v1 endpoint')
    headers = {'Content-Type': 'application/json'}
    if token := credentials():
        headers['Authorization'] = 'Bearer ' + token
    request = Request(endpoint, data=encode(data), headers=headers)
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
            payload = json.load(response)
    except HTTPError as error:
        try:
            problem = json.loads(error.read(65536)).get('error', {})
        except (ValueError, AttributeError):
            problem = {}
        if problem.get('code') and problem.get('message'):
            raise CyToolError(problem['code'], problem['message']) from error
        raise CyToolError(
            'AuthenticationRequired' if error.code in (401, 403) else 'TransportError',
            f'Listener returned HTTP {error.code}',
        ) from error
    if isinstance(payload, dict) and 'error' in payload:
        problem = payload['error']
        raise CyToolError(problem.get('code', 'TransportError'), problem.get('message', 'The request failed'))
    if isinstance(payload, dict) and payload.get('protocolVersion') == '1.0':
        return payload['result']
    return payload


def legacy_request(method, kwargs):
    return dict(protocolVersion='1.0', id=1, method=method, params=kwargs)


def call_remote(endpoint, method, **kwargs):
    return remote_request(endpoint, legacy_request(method, kwargs))


def run_job(call, name, arguments, *, backend='', model='', timeout=None):
    session = call('CreateSession', temporary=False)['sessionId']
    submit_options = dict(queueTimeout=timeout, executionTimeout=timeout) if timeout is not None else {}
    try:
        job = call(
            'SubmitJob',
            sessionId=session,
            operationId=name,
            parameters=arguments,
            backendId=backend,
            modelId=model,
            **submit_options,
        )
        try:
            while job['state'] not in TERMINAL:
                time.sleep(0.05)
                job = call('GetJob', jobId=job['jobId'])
        except KeyboardInterrupt:
            call('CancelJob', jobId=job['jobId'])
            while job['state'] not in TERMINAL:
                job = call('GetJob', jobId=job['jobId'])
        return job
    finally:
        call('CloseSession', sessionId=session)


def add_json_arguments(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--params', default='{}', help='JSON object')
    group.add_argument('--params-file', help='UTF-8 JSON file')


def explicit_actor(runtime):
    token = os.getenv('CYSF_CLIENT_TOKEN') or os.getenv('CYTOOLS_TOKEN')
    return runtime.authenticate(token) if token else local_actor(runtime)


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='CyShaderForge operation catalogue, jobs and MCP server')
    parser.add_argument('--data-dir', default='.cytools')
    parser.add_argument('--connect', help='Existing CyShaderForge /v1 loopback endpoint')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in (
        'describe',
        'list-operations',
        'list-backends',
        'list-models',
        'diagnose',
        'mcp',
        'stdio',
        'sdk-version',
    ):
        commands.add_parser(name)
    describe = commands.add_parser('describe-operation')
    describe.add_argument('operation')
    for name in ('estimate', 'can-run', 'invoke'):
        command = commands.add_parser(name)
        command.add_argument('operation')
        add_json_arguments(command)
        command.add_argument('--backend', default='')
        command.add_argument('--model', default='')
        if name == 'invoke':
            command.add_argument('--timeout', type=float, default=300)
    listener = commands.add_parser('serve')
    listener.add_argument('--port', type=int, default=8766)
    listener.add_argument('--mcp-profile', choices=list(AccessProfile), help='Local access profile (default: free)')
    client = commands.add_parser('create-client')
    client.add_argument('--name', required=True)
    client.add_argument('--permission', action='append', default=[])
    args = parser.parse_args(argv)
    try:
        if args.command == 'sdk-version':
            print_json(sdk_version())
            return 0
        if args.connect:
            if args.command in ('create-client', 'serve'):
                raise CyToolError('InvalidParameters', 'Choose a local data directory for this command')
            if args.command == 'mcp':

                def forward(method, **kwargs):
                    if method == 'direct':
                        return remote_request(args.connect, dict(method='invoke', **kwargs))
                    return call_remote(args.connect, method, **kwargs)

                operations = {row['id']: row for row in forward('ListOperations')}
                proxy = Bridge(
                    SimpleNamespace(operations=operations, root=Path(args.data_dir).resolve()), forward=forward
                )
                try:
                    proxy.stdio(None)
                finally:
                    proxy.close()
                return 0

            def call(method, **kwargs):
                return call_remote(args.connect, method, **kwargs)

            return run_command(args, call)
        with create_runtime(args.data_dir) as runtime:
            if args.command == 'create-client':
                print_json(runtime.create_client(args.name, args.permission))
                return 0
            if args.command == 'serve':
                profile = select_profile(runtime, args.mcp_profile)
                port = listen_local(runtime, args.port, profile)
                if args.mcp_profile:
                    save_profile(runtime, profile)
                print(f'CyShaderForge listening at http://127.0.0.1:{port}/mcp and /v1', file=sys.stderr, flush=True)
                try:
                    while True:
                        time.sleep(1)
                except KeyboardInterrupt:
                    pass
                return 0
            actor = explicit_actor(runtime)
            if args.command == 'mcp':
                runtime.native().stdio(actor)
                return 0
            if args.command == 'stdio':
                for line in sys.stdin:
                    try:
                        value = dispatch_legacy(runtime, actor, json.loads(line))
                    except ValueError as error:
                        value = dict(
                            protocolVersion='1.0', id=None, error=CyToolError('InvalidRequest', str(error)).to_dict()
                        )
                    print(json.dumps(value, ensure_ascii=False), flush=True)
                return 0

            def call(method, **kwargs):
                return invoke_legacy(runtime, actor, method, kwargs)

            return run_command(args, call)
    except (CyToolError, ValueError, OSError) as error:
        if not isinstance(error, CyToolError):
            error = CyToolError('ConfigurationError', str(error))
        print_json({'error': error.to_dict()}, stream=sys.stderr)
        return 1


def run_command(args, call):
    command = args.command
    if command == 'invoke':
        job = run_job(call, args.operation, params(args), backend=args.backend, model=args.model, timeout=args.timeout)
        print_json(job)
        if job['state'] != 'Completed':
            print_json({'error': job['error']}, stream=sys.stderr)
            return 1
        return 0
    if command == 'stdio':
        for line in sys.stdin:
            try:
                request = json.loads(line)
                response = dict(protocolVersion='1.0', id=request.get('id'))
                response['result'] = remote_request(args.connect, request)
            except (CyToolError, ValueError) as error:
                if not isinstance(error, CyToolError):
                    error = CyToolError('InvalidRequest', str(error))
                response = dict(protocolVersion='1.0', id=None, error=error.to_dict())
            print(json.dumps(response, ensure_ascii=False), flush=True)
        return 0
    methods = {
        'describe': 'DescribeTool',
        'list-operations': 'ListOperations',
        'list-backends': 'ListBackends',
        'list-models': 'ListModels',
        'diagnose': 'Diagnose',
        'estimate': 'EstimateResources',
        'can-run': 'CanRun',
        'describe-operation': 'DescribeOperation',
    }
    inputs = {}
    if hasattr(args, 'operation'):
        inputs['operationId'] = args.operation
    if hasattr(args, 'params'):
        inputs.update(parameters=params(args), backendId=args.backend, modelId=args.model)
    print_json(call(methods[command], **inputs))
    return 0
