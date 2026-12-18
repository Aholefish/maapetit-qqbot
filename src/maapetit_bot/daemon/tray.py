"""托盘：无主窗口，仅托盘图标；右键含状态、打开控制台、退出插件（PRD FR-1.2 / FR-1.9）。"""

from __future__ import annotations

import json
import threading
import webbrowser
from pathlib import Path
from typing import Callable

from PIL import Image

from .. import settings

try:
    import pystray
except Exception:  # pragma: no cover
    pystray = None  # type: ignore[assignment]


def _icon_image() -> Image.Image:
    from pathlib import Path
    with Image.open(Path(__file__).resolve().parents[1] / 'assets/avatar.png') as avatar:
        return avatar.resize((64, 64), Image.Resampling.LANCZOS)


class Tray:
    def __init__(
        self,
        on_exit: Callable[[], None],
        on_open_console: Callable[[], None],
        on_stop_bot: Callable[[], None] | None = None,
        on_start_bot: Callable[[], None] | None = None,
    ) -> None:
        self.on_exit = on_exit
        self.on_open_console = on_open_console
        self.on_stop_bot = on_stop_bot
        self.on_start_bot = on_start_bot
        self.icon = None
        self._thread: threading.Thread | None = None

    def _status_text(self) -> str:
        try:
            data = json.loads((settings.data_dir() / "status.json").read_text(encoding="utf-8"))
        except Exception:
            return "机器人已停止 · 守护运行中（开 MaaPetit 自动恢复）"
        host = "宿主运行中" if data.get("host_alive") else "宿主未运行"
        qq = "QQ 已连接" if data.get("qq_connected") else "QQ 未连接"
        task = data.get("task") or "空闲"
        if not data.get("kernel_alive", True):
            return f"{host} · 机器人已停止（开 MaaPetit 自动恢复）"
        return f"{host} · {qq} · {task}"

    def _build(self):
        if pystray is None:
            return None
        menu = pystray.Menu(
            pystray.MenuItem(lambda _: self._status_text(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开控制台", lambda: self.on_open_console(), default=True),
            pystray.MenuItem(
                "启动机器人",
                (lambda: self.on_start_bot()) if self.on_start_bot else None,
                enabled=self.on_start_bot is not None,
            ),
            pystray.MenuItem("停止", (lambda: self.on_stop_bot()) if self.on_stop_bot else None,
                             enabled=self.on_stop_bot is not None),
            pystray.MenuItem("退出", lambda: self.on_exit()),
        )
        icon = pystray.Icon("MaaPetitQQBot", _icon_image(), "MaaPetit QQ 助手", menu)
        return icon

    def start(self) -> bool:
        if pystray is None:
            return False
        self.icon = self._build()
        if self.icon is None:
            return False
        self._thread = threading.Thread(target=self.icon.run, name="tray", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass

    def refresh(self) -> None:
        if self.icon is not None:
            try:
                self.icon.update_menu()
                self.icon.title = "MaaPetit QQ 助手 · " + self._status_text()
            except Exception:
                pass

    @staticmethod
    def open_console() -> None:
        try:
            port = settings.port_file().read_text(encoding="utf-8").strip()
        except OSError:
            port = ""
        if port:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        else:
            webbrowser.open("http://127.0.0.1:18080/")
