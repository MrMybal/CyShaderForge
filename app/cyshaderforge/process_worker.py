"""Own a one-shot shader/compiler subprocess and stop its descendants on cancellation."""

import json
import re
import subprocess
import threading
import time

import psutil

from .jobs import CyToolError


class ProcessWorker:
    def __init__(self, command, *, cwd=None, startup_timeout=10, idle_timeout=60):
        if not command or not all(isinstance(part, str) for part in command):
            raise ValueError('Expected a nonempty process argument list')
        self.command, self.cwd = list(command), cwd
        self.startup_timeout, self.idle_timeout = startup_timeout, idle_timeout
        self.state, self.process, self.last_response = 'Stopped', None, None
        self._lock = threading.RLock()

    def run(self, context, parameters):
        with self._lock:
            if self.process is not None:
                raise CyToolError('Busy', 'Worker already running')
            context.cancellation.check()
            try:
                process = subprocess.Popen(
                    self.command,
                    cwd=self.cwd or context.workspace,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding='utf-8',
                    errors='replace',
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            except OSError as error:
                self.state = 'Failed'
                raise CyToolError('MissingRuntime', str(error)) from error
            self.process, self.state = process, 'Busy'

        failed = True
        try:
            if hasattr(context, 'record_process'):
                context.record_process(process.pid)
            payload = json.dumps(
                dict(protocolVersion='1.0', parameters=parameters, workspace=str(context.workspace)), allow_nan=False
            )
            deadline = time.monotonic() + self.idle_timeout
            while True:
                context.cancellation.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CyToolError('Timeout', 'Worker response deadline exceeded')
                try:
                    stdout, stderr = process.communicate(payload, timeout=min(remaining, 0.05))
                    break
                except subprocess.TimeoutExpired:
                    payload = None
            self.last_response = time.monotonic()
            if stderr:
                diagnostics = re.sub(
                    r'(?i)((?:authorization|token|api[_ -]?key|secret|password)\s*[:=]\s*)[^\r\n]+',
                    r'\1[redacted]',
                    stderr[-2 * 1024**2 :],
                )
                context.path('logs/worker-stderr.log').write_text(diagnostics, encoding='utf-8')
                context.log(diagnostics[-16000:], level='Warning' if process.returncode else 'Info')
            if process.returncode:
                raise CyToolError('WorkerCrashed', f'Worker exited with code {process.returncode}')
            try:
                result = json.loads(stdout)
            except ValueError as error:
                raise CyToolError('ProtocolError', 'Worker output must be one JSON value') from error
            context.cancellation.check()
            failed = False
            return result
        finally:
            self.stop()
            if failed:
                self.state = 'Failed'

    def stop(self):
        with self._lock:
            process = self.process
            if process is not None:
                try:
                    children = psutil.Process(process.pid).children(recursive=True)
                except psutil.NoSuchProcess:
                    children = []
                for child in reversed(children):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                try:
                    if process.poll() is None:
                        process.kill()
                    process.communicate()
                finally:
                    psutil.wait_procs(children, timeout=2)
                    for stream in (process.stdin, process.stdout, process.stderr):
                        if stream is not None:
                            stream.close()
                    self.process = None
            self.state = 'Stopped'

    def release(self, level):
        if level in ('Worker', 'All'):
            self.stop()
