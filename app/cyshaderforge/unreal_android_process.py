"""Cancellable CyToolsCore application worker with an exclusive device/package lease."""

import hashlib
from pathlib import Path
import sys
from cytools_core import CyToolError
from cytools_core.storage import RuntimeLock
from .android_backend import AndroidProcessWorker
from .android_transport import Adb
from .project import ROOT
from .unreal_android import inspect_apk, app_output_directory


class AndroidUnrealWorker(AndroidProcessWorker):
    def __init__(self, device='', timeout=300):
        super().__init__(Adb(device), Path(__file__), timeout)
        self.command = [sys.executable, str(Path(__file__).with_name('unreal_android_worker.py'))]
        self.package = None
        self.destination = None
        self.user = None

    def run(self, context, parameters):
        package = inspect_apk(parameters['apk'])['package']
        directory = ROOT / 'data/android-device-locks'
        directory.mkdir(parents=True, exist_ok=True)
        lock = RuntimeLock(
            directory / (hashlib.sha256((self.adb.serial + '|' + package).encode()).hexdigest() + '.sqlite3')
        )
        try:
            self.package = package
            self.destination = Path(parameters['destination'])
            self.user = self.adb.shell('am get-current-user').stdout.strip()
            if not self.user.isdigit():
                raise ValueError('Android foreground user is unavailable')
            return super().run(context, {**parameters, '_app_lease': True, '_app_user': self.user})
        finally:
            self.package = None
            self.destination = None
            self.user = None
            lock.close()

    def stop(self):
        with self._lock:
            active = bool(self.process and self.process.poll() is None)
            root = self.remote_root
            claimed = False
            if active and root and self.package:
                try:
                    claimed = (
                        self.adb.shell('cat ' + root + '/owned.package', timeout=3, check=False).stdout.strip()
                        == self.package
                    )
                except CyToolError:
                    pass
                if claimed and self.destination and self.destination.is_dir():
                    try:
                        self.adb.command(
                            ['pull', root + '/launch.txt', str(self.destination / 'launch.log')], timeout=3, check=False
                        )
                    except CyToolError:
                        pass
            super().stop()
            # The lease remains held until run() returns, preventing a later job
            # from being force-stopped after this bridge dies.
            if claimed:
                try:
                    self.adb.shell('am force-stop ' + self.package, timeout=5, check=False)
                except CyToolError:
                    pass
                if self.user:
                    try:
                        self.adb.shell(
                            'rm -rf -- ' + app_output_directory(root, self.package, self.user), timeout=5, check=False
                        )
                    except CyToolError:
                        pass
