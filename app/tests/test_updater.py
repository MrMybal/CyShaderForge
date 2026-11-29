from types import SimpleNamespace

from cyshaderforge import updater


def test_update_window_stays_busy_after_cyinstaller_relocates(monkeypatch):
    adapter = updater.CyInstaller()
    adapter.available = True
    adapter.window = SimpleNamespace(poll=lambda: 0)
    running = True
    started = []
    relay = SimpleNamespace(
        info={'name': 'cyinstall-ui.exe'},
        cmdline=lambda: ['cyinstall-ui.exe', 'update', 'ui', '--wait-pid', '123', '--relocated', 'updates'],
        is_running=lambda: running,
    )
    monkeypatch.setattr(updater.os, 'getpid', lambda: 123)
    monkeypatch.setattr(updater.psutil, 'process_iter', lambda _: [SimpleNamespace(info={'name': None}), relay])
    monkeypatch.setattr(adapter, '_launch', lambda *args: started.append(args))

    assert adapter.busy
    adapter.open_window()
    assert not started

    running = False
    assert not adapter.busy
    adapter.open_window()
    assert started == [('update', 'ui', '--wait-pid', '123', '--relaunch')]


def test_startup_hands_off_recovery_to_the_installed_window(monkeypatch):
    adapter = updater.CyInstaller()
    adapter.available = True
    started = []

    def startup(*arguments, codes):
        assert arguments == ('startup',)
        assert codes == (0, 103)
        return 103, {'type': 'result', 'status': 'rollback_suggested'}

    monkeypatch.setattr(adapter, 'run', startup)
    monkeypatch.setattr(adapter, '_launch', lambda *args: started.append(args))

    assert not adapter.startup()
    assert started == [('startup', '--relaunch')]
