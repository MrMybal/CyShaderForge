"""Host DXC compilation with isolated ARM64 Vulkan execution over ADB."""

from pathlib import Path
import platform
import json
import sys
import tempfile
import threading
import uuid
from cytools_core import CyToolError
from cytools_core.workers import ProcessWorker
from .android_transport import Adb, runner_path
from .project import digest
from .vulkan_backend import VulkanBackend


class AndroidProcessWorker(ProcessWorker):
    def __init__(self, adb, runner, timeout):
        super().__init__([sys.executable, str(Path(__file__).with_name('android_worker.py'))], idle_timeout=timeout)
        self.adb, self.runner, self.remote_root = adb, runner, None
        self.levels = None
        self._run_lock = threading.Lock()

    def run(self, context, parameters):
        # The root is known by the parent before starting the bridge, including on cancellation.
        if not self._run_lock.acquire(blocking=False):
            raise CyToolError('Busy', 'Android worker already running')
        try:
            root = '/data/local/tmp/cysf-run-' + uuid.uuid4().hex
            self.remote_root = root
            local = context.path('android-runs/' + root.rsplit('-', 1)[1] + '/anchor').parent
            settings = {
                'adb': str(self.adb.executable),
                'device': self.adb.serial,
                'runner': str(self.runner),
                'root': root,
                'local': str(local),
                'timeout': max(1, self.idle_timeout - 10),
                'levels': self.levels,
            }
            return super().run(context, {**parameters, '_android': settings})
        finally:
            self.remote_root = None
            self._run_lock.release()

    def stop(self):
        with self._lock:
            root = self.remote_root
            active = bool(self.process and self.process.poll() is None)
            super().stop()
            if root and active:
                for operation in (self.adb.cancel, self.adb.cleanup):
                    try:
                        operation(root)
                    except CyToolError:
                        pass


class AndroidVulkanBackend(VulkanBackend):
    def __init__(self, adapter=0, timeout=60, debug=False, device=''):
        self.adapter, self.debug = adapter, debug
        self.probe_timeout = max(20, min(timeout, 120))
        self.worker = runner_path()
        self._worker_sha = digest(self.worker)
        self.adb = Adb(device)
        self.device_identity = self.adb.identity()
        self.dxc = None
        self._probe = None
        self.gpu = AndroidProcessWorker(self.adb, self.worker, timeout)
        self.compiler = ProcessWorker(
            [sys.executable, str(Path(__file__).with_name('compile_worker.py'))], idle_timeout=timeout
        )

    def probe(self):
        with tempfile.TemporaryDirectory(prefix='cysf-android-probe-') as temporary:
            value = self.adb.invoke(
                self.worker,
                '/data/local/tmp/cysf-run-' + uuid.uuid4().hex,
                temporary,
                timeout=self.probe_timeout,
                telemetry=False,
            )
        if not value.get('ok'):
            raise CyToolError('BackendError', value.get('error', 'Android Vulkan discovery failed'))
        self._probe = value
        return value['adapters']

    def environment(self):
        if digest(self.worker) != self._worker_sha:
            raise CyToolError('HardwareChanged', 'Android runner changed; create a new experiment')
        # Stable identity excludes temperatures, battery levels and wall timestamps.
        current = self.adb.identity()
        if current != self.device_identity:
            raise CyToolError('HardwareChanged', 'Android device or firmware changed')
        value = super().environment()
        receipt = self.worker.with_name('build-receipt.json')
        build = json.loads(receipt.read_text(encoding='utf-8-sig')) if receipt.is_file() else None
        if build and build.get('worker_sha256') != self._worker_sha:
            raise ValueError('Android build receipt does not match the runner')
        value.update(
            os='Android ' + current['ro.build.version.release'],
            host_platform=platform.platform(),
            android_runner_build=build,
            execution_target={
                'kind': 'android_adb',
                'abi': 'arm64-v8a',
                'device': current,
                'scope': 'Standalone Vulkan compute/graphics under the ADB shell; Unreal/XR requires a separate host qualification',
            },
            vulkan_loader={
                'path': 'libvulkan.so',
                'identity': 'Android system loader; firmware fingerprint and GPU driver recorded',
            },
            layer_environment={},
        )
        return value

    def execute(self, context, compiled, case, resources, *, benchmark=False, directory=None):
        # The shared native worker checks each stage, format and usage against this device.
        # Graphics readbacks use the same declared output mapping as compute resources.
        # Requested Quest performance levels apply to timed runs only and are always restored.
        levels = (
            (compiled.get('project') or {}).get('benchmark', {}).get('device_performance_levels') if benchmark else None
        )
        self.gpu.levels = levels
        try:
            return super().execute(context, compiled, case, resources, benchmark=benchmark, directory=directory)
        finally:
            self.gpu.levels = None

    def capabilities(self, hardware):
        from .capabilities import describe

        value = describe('vulkan', hardware)
        value['execution_target'] = {'kind': 'android_adb', 'device': self.device_identity}
        value['limits'] = [item for item in value['limits'] if 'Android/Quest' not in item]
        value['limits'].append(
            'Android standalone Vulkan replay: device feature checks are mandatory; Unreal/XR scenes require separate host qualification'
        )
        return value
