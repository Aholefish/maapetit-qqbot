import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(autouse=True)
def isolate_host_processes(monkeypatch):
    from maapetit_bot.win32 import processes
    monkeypatch.setattr(processes.psutil, 'process_iter', lambda *args, **kwargs: iter(()))


@pytest.fixture
def host_path(tmp_path: Path) -> Path:
    """Create a deterministic, sanitized MaaPetit-like fixture tree."""
    messages = tmp_path / "debug" / "messages"
    messages.mkdir(parents=True)
    (tmp_path / "MaaPetit.exe").touch()
    (tmp_path / "interface.json").write_text("{}", encoding="utf-8")
    (messages / "20261220-1.log").write_text(
        '\n'.join((
            '{"timestamp":"2026-12-20T08:00:00+08:00","pid":42,"action":"MaaPetit_CoastalFishing","message":"开始海岸巡逻自动钓鱼（无限巡逻）……"}',
            '{"timestamp":"2026-12-20T08:30:00+08:00","pid":42,"action":"MaaPetit_CoastalFishing","message":"海岸巡逻自动钓鱼结束：共抛竿 10 次，完成收竿 10 次；渔获统计：沙丁鱼 ×10。"}',
        )) + '\n',
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture()
def temp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("MAAPETIT_BOT_HOME", str(tmp_path))
    from maapetit_bot.core.service import ConfigStoreSingleton

    ConfigStoreSingleton._instance = None
    yield tmp_path
    ConfigStoreSingleton._instance = None
