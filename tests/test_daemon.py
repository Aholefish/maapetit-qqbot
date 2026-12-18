"""守护的「跟随 MaaPetit」生命周期：启动即拉起、退出 5 分钟停止。"""

import time

from maapetit_bot.daemon import daemon as daemon_mod


class FakeKernel:
    def __init__(self):
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        return 0


def _daemon(temp_home, monkeypatch, host_alive: bool):
    d = daemon_mod.Daemon()
    d._start_kernel = lambda: setattr(d, "kernel", FakeKernel())
    d._stop_kernel = lambda: setattr(d, "kernel", None)
    monkeypatch.setattr(daemon_mod.processes, "host_running", lambda: host_alive)
    return d


def test_start_kernel_when_host_appears(temp_home, monkeypatch):
    d = _daemon(temp_home, monkeypatch, host_alive=True)
    assert d.kernel is None
    d._follow_host()
    assert d.kernel is not None
    assert d._kernel_owned_by_host is True


def test_stop_kernel_after_grace(temp_home, monkeypatch):
    d = _daemon(temp_home, monkeypatch, host_alive=False)
    d.kernel = FakeKernel()
    d._kernel_owned_by_host = True
    d._host_absent_since = time.monotonic() - 301
    d._follow_host()
    assert d.kernel is None
    assert d._kernel_owned_by_host is False


def test_keep_kernel_within_grace(temp_home, monkeypatch):
    d = _daemon(temp_home, monkeypatch, host_alive=False)
    d.kernel = FakeKernel()
    d._kernel_owned_by_host = True
    d._host_absent_since = time.monotonic() - 60
    d._follow_host()
    assert d.kernel is not None


def test_setup_window_without_host(temp_home, monkeypatch):
    d = _daemon(temp_home, monkeypatch, host_alive=False)
    d.store.config.setup_done = False
    d._startup_at = time.monotonic()
    d._follow_host()
    assert d.kernel is not None
    assert d._kernel_owned_by_host is False


def test_isolated_instance_mutex_name(temp_home):
    from maapetit_bot.core.service import Kernel
    k = Kernel(force_mock=True)
    import ctypes
    first = k._acquire_mutex()
    second = k._acquire_mutex()
    assert first is True and second is False
    from maapetit_bot.daemon.daemon import Daemon
    d = Daemon()
    assert d._mutex.name != 'Local\\MaaPetitQQBotDaemon'
    if k._mutex_handle:
        ctypes.WinDLL('kernel32').CloseHandle(k._mutex_handle)


def test_default_daemon_mutex_stays_global(monkeypatch):
    from maapetit_bot.daemon.daemon import Daemon, MUTEX_NAME
    monkeypatch.delenv('MAAPETIT_BOT_HOME', raising=False)
    d = Daemon()
    assert d._mutex.name == MUTEX_NAME


def test_tray_always_on(temp_home, monkeypatch):
    class FakeTray:
        instances = []

        def __init__(self, **kwargs):
            self.stopped = False
            FakeTray.instances.append(self)

        def start(self):
            return True

        def stop(self):
            self.stopped = True

        def refresh(self):
            pass

    monkeypatch.setattr(daemon_mod, "Tray", FakeTray)
    alive = {"value": True}
    monkeypatch.setattr(daemon_mod.processes, "host_running", lambda: alive["value"])

    d = daemon_mod.Daemon()
    d._sync_tray()
    assert d.tray is not None, "守护启动后应显示托盘"

    alive["value"] = False
    d._sync_tray()
    assert d.tray is not None, "宿主退出后托盘应保持显示"
    assert FakeTray.instances[0].stopped is False

    d.store.update(**{"ui.tray_enabled": False})
    d._sync_tray()
    assert d.tray is None, "设置里关掉托盘才隐藏"
    assert FakeTray.instances[0].stopped is True


def test_tray_follow_host_when_enabled(temp_home, monkeypatch):
    class FakeTray:
        instances = []

        def __init__(self, **kwargs):
            self.stopped = False
            FakeTray.instances.append(self)

        def start(self):
            return True

        def stop(self):
            self.stopped = True

        def refresh(self):
            pass

    monkeypatch.setattr(daemon_mod, "Tray", FakeTray)
    alive = {"value": True}
    monkeypatch.setattr(daemon_mod.processes, "host_running", lambda: alive["value"])

    d = daemon_mod.Daemon()
    d.store.update(**{"ui.tray_follow_host": True})
    d._sync_tray()
    assert d.tray is not None, "宿主在时应显示托盘"

    alive["value"] = False
    d._sync_tray()
    assert d.tray is None, "开启「随宿主显隐」后宿主退出应隐藏"
    assert FakeTray.instances[0].stopped is True

    alive["value"] = True
    d._sync_tray()
    assert d.tray is not None, "宿主回来后应重新显示"
