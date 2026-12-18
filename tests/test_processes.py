"""宿主进程识别：宿主升级改名后仍要能认出来，且不能把插件自己当宿主。"""

from maapetit_bot.win32 import processes as processes_mod


class _FakeProc:
    def __init__(self, pid: int, name: str) -> None:
        self.info = {"pid": pid, "name": name, "create_time": 0.0}


def test_host_detection_tolerates_renamed_host(monkeypatch):
    names = [
        "MaaPetit.exe",
        "MaaPetit_2.exe",
        "MaaPetitBotDaemon.exe",
        "MaaPetitBotCore.exe",
        "MaaPetitQQBot-Setup-0.4.10.exe",
        "chrome.exe",
    ]
    monkeypatch.setattr(
        processes_mod.psutil,
        "process_iter",
        lambda _attrs: [_FakeProc(i, n) for i, n in enumerate(names)],
    )

    found = [p.name for p in processes_mod.host_processes()]

    assert "MaaPetit.exe" in found
    assert "MaaPetit_2.exe" in found, "宿主改名后也要识别"
    assert "MaaPetitBotDaemon.exe" not in found, "插件自己的守护不能当宿主"
    assert "MaaPetitBotCore.exe" not in found, "插件自己的内核不能当宿主"
    assert "MaaPetitQQBot-Setup-0.4.10.exe" not in found, "安装包不能当宿主"
    assert "chrome.exe" not in found


def test_host_running_false_when_only_own_processes(monkeypatch):
    names = ["MaaPetitBotDaemon.exe", "MaaPetitQQBot-Setup-0.4.10.exe"]
    monkeypatch.setattr(
        processes_mod.psutil,
        "process_iter",
        lambda _attrs: [_FakeProc(i, n) for i, n in enumerate(names)],
    )
    assert processes_mod.host_running() is False
