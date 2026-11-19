"""Application job records and scheduler shared by the desktop, terminal and MCP."""

import hashlib
import json
import math
import os
import platform
import secrets
import shutil
import sqlite3
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psutil
from jsonschema import Draft202012Validator


class CyToolError(Exception):
    def __init__(self, code, message, *, details=None, recoverable=False, suggested_action=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details
        self.recoverable = recoverable
        self.suggested_action = suggested_action

    def to_dict(self):
        return dict(
            code=self.code,
            message=self.message,
            technicalDetails=self.details,
            recoverable=self.recoverable,
            suggestedAction=self.suggested_action,
        )


def validate_parameters(value, schema, *, defaults=True):
    value = deepcopy(value)

    def fill(node, spec):
        if isinstance(node, dict):
            for name, definition in spec.get('properties', {}).items():
                if name not in node and 'default' in definition:
                    node[name] = deepcopy(definition['default'])
                if name in node:
                    fill(node[name], definition)
        elif isinstance(node, list) and isinstance(spec.get('items'), dict):
            for item in node:
                fill(item, spec['items'])

    if defaults:
        fill(value, schema)
    problem = next(Draft202012Validator(schema).iter_errors(value), None)
    if problem:
        path = '/'.join(map(str, problem.absolute_path))
        raise CyToolError('InvalidParameters', f'{path or "arguments"}: {problem.message}')
    return value


class RuntimeLock:
    """An OS-released lock, including after abrupt process exit."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=0, check_same_thread=False)
        try:
            self.db.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError as error:
            self.db.close()
            raise CyToolError('Busy', 'Data directory already owned by another runtime') from error

    def close(self):
        self.db.close()


class Store:
    """Read and write the existing SQLite record format."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS records(kind TEXT, id TEXT, value TEXT, PRIMARY KEY(kind,id))')
        self.db.commit()

    def all(self, kind):
        rows = self.db.execute('SELECT id,value FROM records WHERE kind=?', (kind,))
        return {key: json.loads(value) for key, value in rows}

    def put(self, kind, key, data):
        with self.db:
            self.db.execute(
                'INSERT OR REPLACE INTO records VALUES(?,?,?)', (kind, key, json.dumps(data, allow_nan=False))
            )

    def close(self):
        self.db.close()


class CancellationToken:
    def __init__(self, deadline=None):
        self.event = threading.Event()
        self.deadline = deadline
        self.reason = 'Cancelled'

    def cancel(self, reason='Cancelled'):
        if not self.event.is_set():
            self.reason = reason
            self.event.set()

    def check(self):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            self.cancel('Timeout')
        if self.event.is_set():
            raise CyToolError(
                self.reason, 'Job cancelled' if self.reason == 'Cancelled' else 'Execution deadline exceeded'
            )

    def sleep(self, seconds):
        self.event.wait(seconds)
        self.check()


@dataclass(frozen=True)
class Principal:
    client_id: str
    permissions: frozenset[str] = frozenset()


TERMINAL = {'Completed', 'Cancelled', 'Failed'}
PRIORITIES = ('Interactive', 'Critical', 'High', 'Normal', 'Background', 'Low')
READ_ONLY = frozenset(
    {
        'capabilities',
        'devices',
        'desktop_state',
        'desktop_read',
        'desktop_list_jobs',
        'functions_library',
        'functions_query',
        'inspect',
        'memory_search',
        'unreal_android_campaign_inspect',
        'unreal_android_campaign_preview',
        'unreal_batch_inspect',
        'unreal_inspect',
        'unreal_jobs',
        'unreal_scene_inspect',
        'unreal_scene_suite_inspect',
        'unreal_workloads',
        'workspace_context',
    }
)


def now():
    return datetime.now(timezone.utc).isoformat()


def map_strings(value, transform):
    if isinstance(value, str):
        return transform(value)
    if isinstance(value, list):
        return [map_strings(item, transform) for item in value]
    if isinstance(value, dict):
        return {key: map_strings(item, transform) for key, item in value.items()}
    return value


class JobContext:
    def __init__(self, runtime, job, cancellation):
        self.runtime = runtime
        self.job_id = job['jobId']
        self.workspace = Path(job['workspace'])
        self.cancellation = cancellation
        self.job = job

    def path(self, relative):
        target = (self.workspace / relative).resolve()
        if not target.is_relative_to(self.workspace) or target == self.workspace:
            raise CyToolError('AccessDenied', 'Output path must remain inside the job workspace')
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def progress(self, percent, **fields):
        self.cancellation.check()
        with self.runtime.condition:
            self.job['progress'] = {'percent': percent, **fields}
            self.runtime.save_job(self.job)
            self.runtime.emit(self.job, 'JobProgress', self.job['progress'])

    def log(self, message, level='Info'):
        with self.runtime.condition:
            self.runtime.emit(self.job, 'Log', {'level': level, 'message': str(message)})

    def record_process(self, pid):
        try:
            created = psutil.Process(pid).create_time()
        except psutil.NoSuchProcess:
            return
        with self.runtime.condition:
            self.job.setdefault('artifactProcesses', []).append({'pid': pid, 'created': created})
            self.runtime.save_job(self.job)


class Runtime:
    def __init__(self, descriptor, data_dir, *, capacity=None, system=None, event_limit=2000):
        self.descriptor = descriptor
        self.operations = {row['id']: row for row in descriptor['operations']}
        self.root = Path(data_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.ownership = RuntimeLock(self.root / 'runtime.lock.sqlite3')
        try:
            self.store = Store(self.root / 'state.sqlite3')
            identity = self.store.all('settings').get('identity')
            if identity and identity['toolId'] != descriptor['id']:
                raise CyToolError('InvalidState', 'Data directory belongs to another application')
            self.store.put('settings', 'identity', {'toolId': descriptor['id'], 'protocolVersion': '1.0'})
            self.clients = self.store.all('clients')
            self.sessions = self.store.all('sessions')
            self.jobs = self.store.all('jobs')
        except BaseException:
            if hasattr(self, 'store'):
                self.store.close()
            self.ownership.close()
            raise
        self.condition = threading.Condition()
        self.handlers, self.estimators, self.tokens, self.workers = {}, {}, {}, {}
        self.queue = []
        self.executor = self.bridge = None
        self.capacity, self.system = capacity, system
        self.event_log = deque(maxlen=event_limit)
        self.sequence = 0
        self.desktop_context = None
        self.desktop_actions = None
        self.stopping = False
        for job in self.jobs.values():
            if job['state'] not in TERMINAL:
                self.finish(
                    job, error=CyToolError('Interrupted', 'Application closed before job completion', recoverable=True)
                )

    def register(self, operation_id, handler, *, estimate=None):
        self.operation(operation_id)
        if self.executor or operation_id in self.handlers:
            raise CyToolError('InvalidState', 'Operation already registered or runtime already started')
        self.handlers[operation_id] = handler
        if estimate:
            self.estimators[operation_id] = estimate

    def register_worker(self, worker_id, worker):
        with self.condition:
            self.workers[worker_id] = worker

    def start(self):
        if self.stopping:
            raise CyToolError('InvalidState', 'Runtime closed')
        if self.executor is None:
            if self.handlers.keys() != self.operations.keys():
                raise CyToolError('MissingImplementation', 'Operation catalogue and handlers differ')
            self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='CyShaderForge')
            self.executor.submit(self.schedule)
        return self

    def __enter__(self):
        return self.start()

    def __exit__(self, *args):
        self.close()

    def native(self):
        from .cymcp import Bridge

        with self.condition:
            if self.bridge is None:
                self.bridge = Bridge(self)
            return self.bridge

    def publish_desktop_context(self, **values):
        with self.condition:
            self.desktop_context = values

    def invoke_desktop(self, name, args, principal, check, *, chat_read_only=False):
        operation = self.operations[name]
        self.check_operation(principal, operation, chat_read_only=chat_read_only)
        if self.desktop_actions is None:
            raise CyToolError('DesktopRequired', 'Connect to the open CyShaderForge window with --connect')
        return self.desktop_actions.invoke(operation, args, principal, check)

    def close(self):
        if self.stopping:
            return
        with self.condition:
            self.stopping = True
            for token in self.tokens.values():
                token.cancel()
            self.condition.notify_all()
        if self.bridge:
            self.bridge.close()
        if self.executor:
            self.executor.shutdown()
        for worker in self.workers.values():
            worker.stop()
        self.store.close()
        self.ownership.close()

    def operation(self, name):
        if name not in self.operations:
            raise CyToolError('UnknownOperation', f'Unknown operation: {name}')
        return deepcopy(self.operations[name])

    def create_client(self, name='local', permissions=()):
        client_id, token = str(uuid4()), secrets.token_urlsafe(32)
        row = dict(
            clientId=client_id,
            name=name,
            permissions=list(permissions),
            tokenHash=hashlib.sha256(token.encode()).hexdigest(),
        )
        with self.condition:
            self.store.put('clients', client_id, row)
            self.clients[client_id] = row
        return {'clientId': client_id, 'token': token}

    def authenticate(self, token):
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.condition:
            for row in self.clients.values():
                if secrets.compare_digest(digest, row['tokenHash']):
                    return Principal(row['clientId'], frozenset(row['permissions']))
        raise CyToolError('AuthenticationRequired', 'Invalid client credential')

    def create_session(self, principal, *, temporary=True, retention_seconds=3600):
        if (
            type(temporary) is not bool
            or type(retention_seconds) not in (int, float)
            or not 1 <= retention_seconds <= 86400
        ):
            raise CyToolError('InvalidParameters', 'Task retention must be between 1 and 86400 seconds')
        row = dict(
            sessionId=str(uuid4()),
            clientId=principal.client_id,
            createdAt=now(),
            closed=False,
            temporary=temporary,
            retentionSeconds=retention_seconds,
            expiresAt=time.time() + retention_seconds,
        )
        with self.condition:
            self.store.put('sessions', row['sessionId'], row)
            self.sessions[row['sessionId']] = row
        return deepcopy(row)

    def session(self, principal, session_id, *, allow_closed=False):
        row = self.sessions.get(session_id)
        if not row or row['clientId'] != principal.client_id or (row['closed'] and not allow_closed):
            raise CyToolError('AccessDenied', 'Task unavailable')
        return row

    def renew(self, session):
        session['expiresAt'] = time.time() + session.get('retentionSeconds', 3600)
        self.store.put('sessions', session['sessionId'], session)

    def keep_task_alive(self, principal, session_id):
        with self.condition:
            session = self.session(principal, session_id)
            self.renew(session)
            return deepcopy(session)

    def finish_task(self, principal, session_id, *, cancel_running=False):
        with self.condition:
            session = self.session(principal, session_id, allow_closed=True)
            active = [
                job for job in self.jobs.values() if job['sessionId'] == session_id and job['state'] not in TERMINAL
            ]
            if active and not cancel_running:
                raise CyToolError('Busy', 'Task still owns active jobs')
            for job in active:
                self.tokens[job['jobId']].cancel()
            session.update(closed=True, cleanupPending=True)
            self.store.put('sessions', session_id, session)
            self.sweep()
            self.condition.notify_all()
            return deepcopy(session)

    close_session = finish_task

    def configure_inputs(self, root, *, max_bytes=8 * 1024**3, fields=None):
        self.input_root = root.resolve()
        self.input_max_bytes = max_bytes
        self.input_fields = fields or {}

    def workspace(self, job):
        base = self.root / 'Workspaces'
        expected = base / job['clientId'] / job['jobId']
        if expected.resolve() != expected or expected != Path(job['workspace']) or not expected.is_relative_to(base):
            raise CyToolError('AccessDenied', 'Job workspace was redirected')
        return expected

    def sweep(self):
        from .job_files import clean_session

        for session in self.sessions.values():
            expired = session.get('temporary') and time.time() >= session.get('expiresAt', float('inf'))
            if session.get('cleanedAt') or not (session.get('cleanupPending') or expired):
                continue
            jobs = [job for job in self.jobs.values() if job['sessionId'] == session['sessionId']]
            ids = {job['jobId'] for job in jobs}
            if any(
                job['state'] not in TERMINAL
                and (job['jobId'] in ids or ids.intersection(job.get('artifactDependencies', [])))
                for job in self.jobs.values()
            ):
                continue
            try:
                clean_session(self, session, jobs)
            except (OSError, CyToolError) as error:
                session['cleanupError'] = str(error)
            self.store.put('sessions', session['sessionId'], session)

    def check_operation(self, principal, operation, *, chat_read_only=False):
        if not set(operation.get('permissions', ())) <= principal.permissions:
            raise CyToolError('AccessDenied', 'Client lacks operation permissions')
        if (chat_read_only or 'read-only' in principal.permissions) and operation['id'] not in READ_ONLY:
            raise CyToolError('AccessDenied', 'Writing is not enabled for this caller')

    def allowed(self, principal, job):
        return (
            job['clientId'] == principal.client_id
            or job.get('visibility') == 'Global'
            or (job.get('visibility') == 'Shared' and principal.client_id in job.get('sharedWith', ()))
        )

    def check_path(self, principal, path):
        dependencies = set()
        for job in self.jobs.values():
            workspace = Path(job['workspace'])
            if path.is_relative_to(workspace):
                if not self.allowed(principal, job) or job.get('artifactsDeleted'):
                    raise CyToolError('AccessDenied', 'Job artifacts unavailable')
                dependencies.add(job['jobId'])
            elif workspace.is_relative_to(path) and not self.allowed(principal, job):
                raise CyToolError('AccessDenied', 'Path contains another client’s workspace')
        for session in self.sessions.values():
            if session.get('inputDirectory') and session['clientId'] != principal.client_id:
                directory = Path(session['inputDirectory'])
                if path.is_relative_to(directory) or directory.is_relative_to(path):
                    raise CyToolError('AccessDenied', 'Staged inputs belong to another client')
        return dependencies

    def system_resources(self):
        if self.system:
            return self.system
        memory = psutil.virtual_memory()
        machine = platform.machine()
        return dict(
            os=platform.system(),
            osVersion=platform.release(),
            architecture={'amd64': 'x64', 'x86_64': 'x64', 'arm64': 'ARM64', 'aarch64': 'ARM64'}.get(
                machine.lower(), machine
            ),
            cpu=platform.processor(),
            ramTotalBytes=memory.total,
            ramFreeBytes=memory.available,
            diskFreeBytes=shutil.disk_usage(self.root).free,
            cpuThreads=os.cpu_count() or 1,
            cpuCores=psutil.cpu_count(logical=False),
            gpus=[],
            gpuDiscoveryComplete=False,
            computeBackends=['CPU'],
        )

    def resource_budget(self):
        if self.capacity is not None:
            return deepcopy(self.capacity)
        system = self.system_resources()
        return dict(
            ramBytes=system['ramFreeBytes'],
            diskBytes=system['diskFreeBytes'],
            cpuThreads=system['cpuThreads'],
            vramBytes={gpu['id']: gpu['vramFreeBytes'] for gpu in system['gpus']},
        )

    def resource_status(self):
        capacity = self.resource_budget()
        available = deepcopy(capacity)
        with self.condition:
            for job_id in self.tokens:
                job = self.jobs[job_id]
                if job['state'] in ('Running', 'Cancelling'):
                    for key in ('ramBytes', 'diskBytes', 'cpuThreads'):
                        if key in available:
                            available[key] = max(0, available[key] - job['resourceEstimate'].get(key, 0))
        return dict(capacity=capacity, available=available)

    def status(self):
        with self.condition:
            sessions = [row for row in self.sessions.values() if not row['closed']]
            workers = [getattr(worker, 'process', None) for worker in self.workers.values()]
            return dict(
                toolId=self.descriptor['id'],
                activeClients=len({row['clientId'] for row in sessions}),
                activeSessions=len(sessions),
                queuedJobs=len(self.queue),
                runningJobs=len(self.tokens) - len(self.queue),
                resources=self.resource_status(),
                acceptingJobs=self.executor is not None and not self.stopping,
                runningWorkers=sum(process is not None and process.poll() is None for process in workers),
                unknownWorkers=0,
            )

    def estimate_resources(self, name, parameters, backend_id='', model_id=''):
        if backend_id or model_id:
            raise CyToolError(
                'UnsupportedBackend' if backend_id else 'UnsupportedModel',
                'Select the backend or model in the operation arguments',
            )
        op = self.operation(name)
        args = validate_parameters(parameters, op['inputSchema'])
        estimate = dict(op.get('resourceRequirements', {}))
        if name in self.estimators:
            estimate.update(self.estimators[name](args, None, None))
        return estimate

    def can_run(self, name, parameters, backend_id='', model_id=''):
        try:
            if self.operations.get(name, {}).get('execution') == 'desktop' and self.desktop_actions is None:
                raise CyToolError('DesktopRequired', 'Connect to an open CyShaderForge window')
            estimate = self.estimate_resources(name, parameters, backend_id, model_id)
            budget = self.resource_status()
            for key, error in (('ramBytes', 'InsufficientRAM'), ('diskBytes', 'InsufficientDisk')):
                if estimate.get(key, 0) > budget['capacity'].get(key, float('inf')):
                    raise CyToolError(error, 'Requested resources exceed the application capacity')
        except (CyToolError, OSError, ValueError, KeyError) as error:
            if not isinstance(error, CyToolError):
                error = CyToolError('InvalidParameters', str(error))
            return dict(canRun=False, status=error.code, error=error.to_dict())
        return dict(
            canRun=True,
            status='CanRun',
            estimate=estimate,
            waitingForResources=any(
                estimate.get(key, 0) > budget['available'].get(key, float('inf')) for key in ('ramBytes', 'diskBytes')
            ),
            waitingForConcurrency=bool(self.tokens),
            platformStatus='Experimental',
            suggestions=[],
        )

    def submit(
        self,
        principal,
        session_id,
        operation_id,
        parameters,
        *,
        backend_id='',
        model_id='',
        priority='Normal',
        queue_timeout=None,
        execution_timeout=None,
        chat_read_only=False,
    ):
        operation = self.operation(operation_id)
        self.check_operation(principal, operation, chat_read_only=chat_read_only)
        if priority not in PRIORITIES or any(
            type(value) not in (int, float) or not math.isfinite(value) or value <= 0
            for value in (queue_timeout, execution_timeout)
            if value is not None
        ):
            raise CyToolError('InvalidParameters', 'Invalid job priority or timeout')
        args = validate_parameters(parameters, operation['inputSchema'])
        with self.condition:
            if self.stopping or self.executor is None:
                raise CyToolError('InvalidState', 'Runtime is not accepting jobs')
            session = self.session(principal, session_id)
            dependencies = set()

            def check(value):
                if value and len(value) < 32768 and '\n' not in value:
                    try:
                        path = Path(value)
                        if not path.anchor and len(path.parts) <= 1 and not path.exists():
                            return value
                        path = path.resolve()
                    except (OSError, ValueError):
                        return value
                    dependencies.update(self.check_path(principal, path))
                return value

            map_strings(args, check)
            feasibility = self.can_run(operation_id, args, backend_id, model_id)
            if not feasibility['canRun']:
                raise CyToolError(feasibility['status'], feasibility['error']['message'])
            job_id = str(uuid4())
            row = dict(
                jobId=job_id,
                clientId=principal.client_id,
                sessionId=session_id,
                workspaceId=str(uuid4()),
                workspace=str(self.root / 'Workspaces' / principal.client_id / job_id),
                toolId=self.descriptor['id'],
                operationId=operation_id,
                backendId=backend_id,
                modelId=model_id,
                parameters=args,
                priority=priority,
                createdAt=now(),
                startedAt=None,
                finishedAt=None,
                state='Queued',
                progress={'percent': 0},
                outputs=None,
                error=None,
                visibility='Owner',
                sharedWith=[],
                resourceEstimate=feasibility['estimate'],
                queueTimeout=queue_timeout,
                executionTimeout=execution_timeout,
                artifactDependencies=sorted(dependencies),
                artifactsDeleted=False,
            )
            self.workspace(row).mkdir(parents=True)
            self.renew(session)
            self.save_job(row)
            self.jobs[job_id] = row
            self.tokens[job_id] = CancellationToken()
            self.queue.append((PRIORITIES.index(priority), time.monotonic(), job_id))
            self.emit(row, 'JobQueued', {'state': 'Queued'})
            self.condition.notify_all()
            return deepcopy(row)

    def save_job(self, job):
        self.store.put('jobs', job['jobId'], job)

    def emit(self, job, event, data):
        self.sequence += 1
        self.event_log.append(
            dict(
                sequence=self.sequence,
                type=event,
                timestamp=now(),
                jobId=job['jobId'],
                toolId=self.descriptor['id'],
                sessionId=job['sessionId'],
                clientId=job['clientId'],
                data=deepcopy(data),
            )
        )

    def events(self, principal, after=0):
        with self.condition:
            visible = [
                deepcopy(event)
                for event in self.event_log
                if event['sequence'] > after and self.allowed(principal, self.jobs[event['jobId']])
            ]
            return dict(
                events=visible,
                cursor=self.sequence,
                gap=bool(self.event_log and after and after < self.event_log[0]['sequence'] - 1),
            )

    def get_job(self, principal, job_id):
        with self.condition:
            row = self.jobs.get(job_id)
            if not row or not self.allowed(principal, row):
                raise CyToolError('AccessDenied', 'Job unavailable')
            if row['state'] == 'Queued' and row.get('queueTimeout'):
                entry = next(item for item in self.queue if item[2] == job_id)
                if time.monotonic() - entry[1] >= row['queueTimeout']:
                    self.queue.remove(entry)
                    self.tokens.pop(job_id)
                    self.finish(row, error=CyToolError('Timeout', 'Queue deadline exceeded'))
                    self.condition.notify_all()
            return deepcopy(row)

    def list_jobs(self, principal):
        with self.condition:
            return [deepcopy(job) for job in self.jobs.values() if self.allowed(principal, job)]

    def share_job(self, principal, job_id, visibility, shared_with):
        with self.condition:
            row = self.require_owner(principal, job_id)
            if visibility not in ('Owner', 'Shared', 'Global'):
                raise CyToolError('InvalidParameters', 'Unknown job visibility')
            row.update(visibility=visibility, sharedWith=shared_with if visibility == 'Shared' else [])
            self.save_job(row)
            return deepcopy(row)

    def require_owner(self, principal, job_id):
        if job_id not in self.jobs or self.jobs[job_id]['clientId'] != principal.client_id:
            raise CyToolError('AccessDenied', 'Job unavailable')
        return self.jobs[job_id]

    def cancel(self, principal, job_id):
        with self.condition:
            row = self.require_owner(principal, job_id)
            if job_id in self.tokens:
                self.tokens[job_id].cancel()
                if row['state'] == 'Queued':
                    self.queue[:] = [entry for entry in self.queue if entry[2] != job_id]
                    self.tokens.pop(job_id)
                    self.finish(row, error=CyToolError('Cancelled', 'Job cancelled'))
                elif row['state'] == 'Running':
                    row['state'] = 'Cancelling'
                    self.save_job(row)
                    self.emit(row, 'JobCancelling', {'state': 'Cancelling'})
            self.condition.notify_all()
            return deepcopy(row)

    def finish(self, job, *, outputs=None, error=None):
        state = 'Completed' if error is None else 'Cancelled' if error.code == 'Cancelled' else 'Failed'
        job.update(state=state, finishedAt=now(), outputs=outputs, error=error.to_dict() if error else None)
        if state == 'Completed':
            job['progress']['percent'] = 100
        self.save_job(job)
        self.emit(job, 'Job' + state, {'state': state})

    def wait(self, principal, job_id, timeout=30):
        with self.condition:
            self.condition.wait_for(lambda: self.get_job(principal, job_id)['state'] in TERMINAL, timeout)
            return self.get_job(principal, job_id)

    def schedule(self):
        while True:
            with self.condition:
                self.sweep()
                if not self.queue:
                    if self.stopping:
                        return
                    self.condition.wait(1)
                    continue
                item = min(self.queue)
                self.queue.remove(item)
                _, queued, job_id = item
                job = self.jobs[job_id]
                token = self.tokens[job_id]
                queue_timeout = job['queueTimeout']
                if queue_timeout and time.monotonic() - queued >= queue_timeout:
                    token.cancel('Timeout')
                if job['executionTimeout']:
                    token.deadline = time.monotonic() + job['executionTimeout']
                job.update(state='Running', startedAt=now())
                self.save_job(job)
                self.emit(job, 'JobStarted', {'state': 'Running'})
            self.execute(job, token)

    def execute(self, job, token):
        from .job_files import prepare_inputs

        output, error = None, None
        try:
            token.check()
            context = JobContext(self, job, token)
            args = prepare_inputs(self, job, deepcopy(job['parameters']))
            token.check()
            result = self.handlers[job['operationId']](context, args)
            token.check()
            try:
                output = validate_parameters(
                    result, self.operations[job['operationId']]['outputSchema'], defaults=False
                )
                json.dumps(output, allow_nan=False)
            except (CyToolError, ValueError) as invalid:
                raise CyToolError('InvalidOutput', str(invalid)) from invalid
        except CyToolError as failure:
            error = failure
        except Exception as failure:
            error = CyToolError('InternalError', str(failure))
        with self.condition:
            self.finish(job, outputs=output if error is None else None, error=error)
            if self.bridge and not self.stopping and job['operationId'] not in READ_ONLY:
                try:
                    self.bridge.publish_workspace()
                except CyToolError as failure:
                    self.emit(job, 'Log', {'level': 'Warning', 'message': str(failure)})
            self.tokens.pop(job['jobId'], None)
            self.renew(self.sessions[job['sessionId']])
            self.condition.notify_all()
