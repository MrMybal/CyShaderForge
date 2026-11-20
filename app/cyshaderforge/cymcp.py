"""Python adapter for the source-built CyMCPSDK registry and transports."""

import json
import os
import threading
from ctypes import CDLL, CFUNCTYPE, POINTER, byref, c_char_p, c_int, c_void_p, string_at
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from .jobs import READ_ONLY, TERMINAL, CyToolError, Principal
from .mcp_access import AccessProfile
from .project import ROOT
from .tool_protocol import (
    CONTROLS,
    OBJECT,
    SESSION_ID,
    SUBMIT_OPTIONS,
    WRITES,
    dispatch_legacy,
    invoke_legacy,
    schema,
)

_CALLBACK = CFUNCTYPE(None, c_char_p, c_char_p, c_char_p, c_void_p, c_void_p)
_EVENTS = CFUNCTYPE(None, c_char_p, c_char_p)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')


@lru_cache
def sdk_library():
    configured = os.getenv('CYSF_CYMCP_DLL')
    paths = (
        [Path(configured)]
        if configured
        else [
            ROOT / 'runtime/build/Release/cysf-cymcp.dll',
            ROOT / 'runtime/build/Debug/cysf-cymcp.dll',
        ]
    )
    dll = next((path.resolve() for path in paths if path.is_file()), None)
    if dll is None:
        raise CyToolError('MissingRuntime', 'Build the CyMCPSDK bridge with app/scripts/build.ps1')
    lib = CDLL(str(dll))
    signatures = {
        'version': (c_void_p, ()),
        'open': (c_void_p, (c_char_p, _CALLBACK, POINTER(c_void_p))),
        'close': (None, (c_void_p,)),
        'set_reply': (None, (c_void_p, c_char_p)),
        'free': (None, (c_void_p,)),
        'cancelled': (c_int, (c_void_p,)),
        'invoke': (c_void_p, (c_void_p, c_char_p, c_char_p)),
        'stdio': (c_void_p, (c_void_p,)),
        'publish_workspace': (c_void_p, (c_void_p,)),
        'listen_profile': (c_void_p, (c_void_p, c_char_p, c_char_p, c_int)),
        'stop': (None, (c_void_p,)),
        'chat_new': (c_void_p, (c_void_p, c_char_p, POINTER(c_void_p))),
        'chat_open': (c_void_p, (c_void_p,)),
        'chat_send': (c_void_p, (c_void_p, c_char_p, c_int, _EVENTS)),
        'chat_history': (c_void_p, (c_void_p,)),
        'chat_cancel': (None, (c_void_p,)),
        'chat_reset_cancel': (None, (c_void_p,)),
        'chat_close': (None, (c_void_p,)),
    }
    for name, (result, args) in signatures.items():
        fn = getattr(lib, 'cysf_' + name, None)
        if fn is None:
            raise CyToolError('MissingRuntime', 'Rebuild the CyMCPSDK bridge with app/scripts/build.ps1')
        fn.restype, fn.argtypes = result, args
    return lib


def result(lib, pointer):
    if not pointer:
        raise CyToolError('InternalError', 'No response from the CyMCPSDK bridge')
    try:
        value = json.loads(string_at(pointer))
    finally:
        lib.cysf_free(pointer)
    if 'error' in value:
        error = value['error']
        raise CyToolError(error['code'], error['message'])
    return value['result']


def sdk_version():
    lib = sdk_library()
    return result(lib, lib.cysf_version())


def sdk_schema(spec):
    """Project the SDK 0.7.0 schema profile. The application additionally validates the full schema."""
    converted = {key: value for key, value in spec.items() if key not in ('pattern', 'multipleOf', 'x-cy-kind')}
    if 'properties' in converted:
        converted['properties'] = {key: sdk_schema(value) for key, value in converted['properties'].items()}
    for key in ('items', 'additionalProperties', 'not', 'if', 'then', 'else'):
        if isinstance(converted.get(key), dict):
            converted[key] = sdk_schema(converted[key])
    for key in ('anyOf', 'allOf', 'oneOf'):
        if key in converted:
            converted[key] = [sdk_schema(item) for item in converted[key]]
    return converted


def catalogue(runtime):
    def row(name, description, inputs, outputs, read_only, business=False):
        return dict(
            name=name,
            description=description,
            input=sdk_schema(inputs),
            output=sdk_schema(outputs),
            read_only=read_only,
            business=business,
        )

    job_envelope = schema({'result': OBJECT}, ('result',))
    for name, spec in runtime.operations.items():
        yield row(
            name,
            spec['description'],
            spec['inputSchema'],
            spec['outputSchema'] or OBJECT,
            name in READ_ONLY,
            business=True,
        )
        yield row(
            'op_' + name,
            spec['description'] + ' Starts a job; poll cy_get_job with jobId.',
            schema(dict(parameters=spec['inputSchema'], **SESSION_ID, **SUBMIT_OPTIONS), ('parameters',)),
            job_envelope,
            False,
        )
    for name, (method, inputs, description) in CONTROLS.items():
        yield row('cy_' + name, description, inputs, schema({'result': {}}, ('result',)), method not in WRITES)


def settings(runtime):
    metrics = os.getenv('CYSF_MCP_METRICS') == '1'
    spool = os.getenv('CYSF_MCP_SPOOL') == '1'
    files = {'functions': 'FUNCTION_FIRST_WORKFLOW.md', 'integration': 'INTEGRATION.md'}
    return dict(
        operations=list(catalogue(runtime)),
        documents={
            name: path.read_text(encoding='utf-8')
            for name, file in files.items()
            if (path := ROOT / 'app/docs' / file).is_file()
        },
        cache_ttl_ms=int(os.getenv('CYSF_MCP_CACHE_MS', '30000')),
        notifications=os.getenv('CYSF_MCP_NOTIFICATIONS', '1') == '1',
        metrics=str(runtime.root / 'metrics.jsonl') if metrics else '',
        spool=str(runtime.root / 'mcp-spool') if spool else '',
        result_ttl_ms=int(os.getenv('CYSF_MCP_RESULT_TTL_MS', '300000')),
        result_disk_bytes=int(os.getenv('CYSF_MCP_DISK_BYTES', str(1024**3))),
        inline_bytes=int(os.getenv('CYSF_MCP_INLINE_BYTES', '32768')),
        chunk_bytes=int(os.getenv('CYSF_MCP_CHUNK_BYTES', '32768')),
        spool_threshold=int(os.getenv('CYSF_MCP_SPOOL_THRESHOLD', str(1024**2))),
    )


class Bridge:
    def __init__(self, runtime, *, forward=None):
        self.runtime = runtime
        self.lib = sdk_library()
        self.handle = c_void_p()
        self.callback = _CALLBACK(self.dispatch)
        self.clients = {}
        self.tasks = {}
        self.ephemeral = {}
        self.forward = forward
        self.forward_lock = threading.Lock()
        self.forward_task = None
        self.forward_tasks = set()
        self.interrupts = {}
        self.options = settings(runtime)
        result(self.lib, self.lib.cysf_open(encode(self.options), self.callback, byref(self.handle)))

    def attach(self, role, principal, *, session=None):
        self.clients[role] = principal
        if session:
            self.tasks[role, False] = session

    def task(self, role, actor, temporary):
        with self.runtime.condition:
            task = self.tasks.get((role, temporary))
            if task is None or self.runtime.sessions[task]['closed']:
                task = self.runtime.create_session(actor, temporary=temporary)['sessionId']
                self.tasks[role, temporary] = task
                if temporary:
                    self.ephemeral[task] = actor
        return task

    def dispatch(self, name, data, role, context, output):
        try:
            reply = {'result': self.invoke_host(name.decode(), json.loads(data), role.decode(), context)}
            payload = encode(reply)
        except CyToolError as error:
            payload = encode({'error': error.to_dict()})
        except Exception as error:
            payload = encode({'error': {'code': 'ApplicationError', 'message': str(error)}})
        self.lib.cysf_set_reply(output, payload)

    def invoke_host(self, name, args, role, context):
        if self.forward:
            return self.forward_call(name, args)
        actor = self.clients.get(role)
        if actor is None:
            raise CyToolError('AccessDenied', 'No application identity for this connection')
        if name == '$legacy':
            return dispatch_legacy(self.runtime, actor, args)
        if name.startswith('op_'):
            business = name[3:]
            task = args.pop('sessionId', None) or self.task(role, actor, True)
            if self.ephemeral.get(task) != actor:
                raise CyToolError('AccessDenied', 'Task unavailable on this connection')
            return {
                'result': invoke_legacy(
                    self.runtime, actor, 'SubmitJob', dict(sessionId=task, operationId=business, **args)
                )
            }
        if name.startswith('cy_'):
            method = CONTROLS[name[3:]][0]
            if method in ('FinishTask', 'KeepTaskAlive', 'ImportFile'):
                args.setdefault('sessionId', self.task(role, actor, True))
                if self.ephemeral.get(args['sessionId']) != actor:
                    raise CyToolError('AccessDenied', 'Task unavailable on this connection')
            if method == 'CreateSession':
                args['temporary'] = True
            value = invoke_legacy(self.runtime, actor, method, args)
            if method == 'CreateSession':
                self.ephemeral[value['sessionId']] = actor
            return {'result': value}

        def check():
            cancelled = self.lib.cysf_cancelled(context)
            interrupt = self.interrupts.get(role)
            if cancelled == 2:
                raise CyToolError('Timeout', 'Desktop action reached its deadline')
            if cancelled or (interrupt and interrupt.is_set()):
                raise CyToolError('Cancelled', 'Operation cancelled')

        operation = self.runtime.operations.get(name)
        if operation and operation.get('execution') == 'desktop':
            return self.runtime.invoke_desktop(name, args, actor, check, chat_read_only=role == 'chat-read')
        if role.startswith('chat-') and name == 'optimize' and args.get('url'):
            configured = os.getenv('CYSF_LLM_URL', 'http://127.0.0.1:11434/v1')
            if args['url'] != configured:
                raise CyToolError('AccessDenied', 'The assistant uses the optimization endpoint configured by the user')
        task = self.task(role, actor, False)
        job = self.runtime.submit(actor, task, name, args, chat_read_only=role == 'chat-read')
        job_id = job['jobId']
        while job['state'] not in TERMINAL:
            if self.lib.cysf_cancelled(context) or (role in self.interrupts and self.interrupts[role].is_set()):
                self.runtime.cancel(actor, job_id)
            job = self.runtime.wait(actor, job_id, 0.05)
        if job['error']:
            error = job['error']
            raise CyToolError(error['code'], error['message'], details=error.get('technicalDetails'))
        return job['outputs']

    def request(self, request, role='local'):
        return result(self.lib, self.lib.cysf_invoke(self.handle, encode(request), role.encode()))

    def invoke(self, actor, name, arguments, *, session=None):
        from concurrent.futures import ThreadPoolExecutor, TimeoutError

        role = 'cli-' + uuid4().hex
        self.attach(role, actor, session=session)
        interrupted = self.interrupts[role] = threading.Event()
        request = {'method': 'invoke', 'name': name, 'arguments': arguments}
        try:
            with ThreadPoolExecutor(max_workers=1) as worker:
                call = worker.submit(self.request, request, role)
                while True:
                    try:
                        return call.result(timeout=0.1)
                    except TimeoutError:
                        continue
                    except KeyboardInterrupt:
                        interrupted.set()
        finally:
            self.clients.pop(role, None)
            self.interrupts.pop(role, None)
            owned = self.tasks.pop((role, False), None)
            if owned and not session:
                self.runtime.finish_task(actor, owned, cancel_running=True)

    def forward_call(self, name, args):
        if not (name.startswith('op_') or name.startswith('cy_')):
            return self.forward('direct', name=name, arguments=args)
        method = 'SubmitJob' if name.startswith('op_') else CONTROLS[name[3:]][0]
        if method in ('SubmitJob', 'FinishTask', 'KeepTaskAlive', 'ImportFile'):
            with self.forward_lock:
                if 'sessionId' not in args:
                    if not self.forward_task:
                        self.forward_task = self.forward('CreateSession', temporary=True)['sessionId']
                        self.forward_tasks.add(self.forward_task)
                    args['sessionId'] = self.forward_task
                if args['sessionId'] not in self.forward_tasks:
                    raise CyToolError('AccessDenied', 'Task unavailable on this connection')
        if method == 'SubmitJob':
            args['operationId'] = name[3:]
        if method == 'CreateSession':
            args['temporary'] = True
        value = self.forward(method, **args)
        with self.forward_lock:
            if method == 'CreateSession':
                self.forward_tasks.add(value['sessionId'])
            if method == 'FinishTask' and args['sessionId'] == self.forward_task:
                self.forward_task = None
        return {'result': value}

    def stdio(self, actor):
        self.attach('local', actor)
        try:
            result(self.lib, self.lib.cysf_stdio(self.handle))
        finally:
            for task, owner in list(self.ephemeral.items()):
                self.runtime.finish_task(owner, task, cancel_running=True)

    def listen(self, actor, token, port, *, profile=AccessProfile.FREE):
        profile = AccessProfile(profile)
        if not profile.controls_operations:
            permissions = {'manageResources'}
            for operation in self.runtime.operations.values():
                permissions.update(operation.get('permissions', ()))
            actor = Principal(actor.client_id, frozenset((actor.permissions | permissions) - {'read-only'}))
        self.attach('remote', actor)
        return result(self.lib, self.lib.cysf_listen_profile(self.handle, profile.encode(), token.encode(), port))

    def publish_workspace(self):
        result(self.lib, self.lib.cysf_publish_workspace(self.handle))

    def close(self):
        if self.handle:
            self.lib.cysf_stop(self.handle)
            self.lib.cysf_close(self.handle)
            self.handle = None
        if self.forward:
            for task in self.forward_tasks:
                try:
                    self.forward('FinishTask', sessionId=task, cancelRunning=True)
                except (CyToolError, OSError):
                    pass
