"""Process adapter for the CyInstaller engine at the product root."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess

import psutil

from .app_paths import MANAGED, ROOT


class CyInstaller:
    def __init__(self):
        self.managed = MANAGED
        self.directory = ROOT / '_cyinstall'
        if not self.directory.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError('The CyInstaller directory must belong to this application copy.')
        self.engine = self.directory / 'cyinstall.exe'
        self.ui = self.directory / 'cyinstall-ui.exe'
        self.status = ''
        self.available = self.managed and all(
            path.is_file() for path in (self.engine, self.ui, self.directory / 'app-install.json')
        )
        if self.managed and not self.available:
            self.status = 'The CyInstaller installation needs repair. Run the trusted offline setup.'
        self.worker = None
        self.check = None
        self.window = None
        self.relay = None

    def run(self, *arguments, codes=(0,), timeout=15):
        proc = subprocess.run(
            [str(self.engine), '--json', '--non-interactive', *arguments],
            cwd=self.directory, capture_output=True, encoding='utf-8', errors='replace', timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        result = None
        for line in proc.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get('type') == 'result':
                result = event
        if proc.returncode not in codes or result is None:
            details = (result or {}).get('message') or proc.stderr.strip()
            raise RuntimeError(details or f'CyInstaller returned {proc.returncode} for {arguments[0]}.')
        return proc.returncode, result

    def _launch(self, *arguments):
        self.window = subprocess.Popen(
            [str(self.ui), *arguments], cwd=self.directory,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )

    def startup(self):
        """Return false when the installed engine takes over recovery."""
        if self.available:
            try:
                code, _ = self.run('startup', codes=(0, 103))
                if code == 103:
                    self._launch('startup', '--relaunch')
                    return False
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                self.status = f'CyInstaller startup check failed: {error}'
        return True

    def initialized(self):
        if self.available and self.worker is None:
            self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='CyInstaller')
            self.check = self.worker.submit(self._confirm_and_check)

    def _confirm_and_check(self):
        self.run('confirm')
        return self.run('check', '--auto', codes=(0, 100, 102), timeout=20)

    @property
    def busy(self):
        if self.check is not None:
            return True
        if self.window is not None:
            if self.window.poll() is None:
                return True
            self.window = None
            self.relay = self._update_relay()
        return self.relay is not None and self.relay.is_running()

    def _update_relay(self):
        # The installed UI detaches a temporary copy so the engine can replace itself on Windows.
        wait_pid = str(os.getpid())
        for process in psutil.process_iter(['name']):
            if (process.info['name'] or '').lower() != self.ui.name:
                continue
            try:
                args = process.cmdline()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            if '--relocated' in args and any(
                flag == '--wait-pid' and value == wait_pid for flag, value in zip(args, args[1:])
            ):
                return process
        return None

    def open_window(self):
        if self.available and not self.busy:
            self._launch('update', 'ui', '--wait-pid', str(os.getpid()), '--relaunch')

    def poll(self):
        if self.check is None or not self.check.done():
            return
        try:
            code, _ = self.check.result()
            if code == 100:
                self.status = 'An update is available. Open CyInstaller for details.'
            elif code == 102:
                self.status = 'An update is ready. Open CyInstaller to install it.'
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            self.status = f'CyInstaller could not check for updates: {error}'
        finally:
            self.check = None

    def close(self):
        if self.worker:
            self.worker.shutdown(wait=False, cancel_futures=True)
