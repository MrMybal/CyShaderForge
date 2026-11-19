import json
import time
import sys
from pathlib import Path
import psutil
import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge.jobs import CancellationToken
from cyshaderforge.process_worker import ProcessWorker
from cyshaderforge.tool import create_runtime
from cyshaderforge.project import ROOT
from cyshaderforge.history import History


def wait(runtime, actor, job):
    deadline = time.monotonic() + 180
    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
        assert time.monotonic() < deadline
        time.sleep(0.02)
        job = runtime.get_job(actor, job['jobId'])
    return job


def test_manifest_exposes_agent_loop_without_loading_ui(tmp_path):
    with create_runtime(tmp_path / 'runtime') as runtime:
        ids = {op['id'] for op in runtime.descriptor['operations']}
        assert {'run', 'prepare', 'propose', 'inspect', 'select', 'export'} <= ids
        assert 'cyui' not in sys.modules
        actor = runtime.authenticate(runtime.create_client('A')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        job = wait(runtime, actor, runtime.submit(actor, session, 'inspect', {'experiment': str(tmp_path / 'absent')}))
        assert job['state'] == 'Failed'
        other = runtime.authenticate(runtime.create_client('B')['token'])
        with pytest.raises(CyToolError):
            runtime.get_job(other, job['jobId'])


def test_interrupted_variant_remains_in_graph(tmp_path):
    with History(tmp_path / 'e') as h:
        vid = h.add(None, 'sha', {'provider': 'test'})
    with History(tmp_path / 'e') as h:
        assert h.get(vid)['status'] == 'interrupted'


class Context:
    def __init__(self, path):
        self.workspace = path
        self.cancellation = CancellationToken()

    def path(self, p):
        target = self.workspace / p
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def log(self, *a, **k):
        pass


def test_worker_timeout_stops_the_owned_child(tmp_path):
    worker = ProcessWorker([sys.executable, '-c', 'import time; time.sleep(60)'], idle_timeout=0.15)
    with pytest.raises(CyToolError, match='deadline'):
        worker.run(Context(tmp_path), {})
    assert worker.process is None and worker.state == 'Failed'


def test_cancellation_stops_before_return(tmp_path):
    import threading

    worker = ProcessWorker([sys.executable, '-c', 'import time; time.sleep(60)'], idle_timeout=30)
    context = Context(tmp_path)
    timer = threading.Timer(0.15, context.cancellation.cancel)
    timer.start()
    try:
        with pytest.raises(CyToolError):
            worker.run(context, {})
    finally:
        timer.cancel()
    assert worker.process is None
