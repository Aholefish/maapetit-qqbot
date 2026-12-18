import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

HOST = Path(r"E:\buff\maapetit")


@pytest.fixture(scope="session")
def host_path() -> Path:
    if not (HOST / "debug" / "messages").is_dir():
        pytest.skip("未找到 MaaPetit 宿主目录，跳过真实数据回归")
    return HOST


@pytest.fixture()
def temp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("MAAPETIT_BOT_HOME", str(tmp_path))
    from maapetit_bot.core.service import ConfigStoreSingleton

    ConfigStoreSingleton._instance = None
    yield tmp_path
    ConfigStoreSingleton._instance = None
