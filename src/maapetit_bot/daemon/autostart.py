"""用户级自启（HKCU\\...\\Run），无需管理员（PRD FR-1.1 / FR-6.1）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

VALUE_NAME = "MaaPetitQQBot"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launcher_path() -> str:
    """返回写进注册表的命令行。

    打包后指向守护 exe；开发环境指向仓库根目录的 launcher.py。
    """
    if sys.platform != "win32":
        return ""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        daemon = exe.with_name("MaaPetitBotDaemon.exe")
        target = daemon if daemon.exists() else exe
        return f'"{target}" daemon'
    root = Path(__file__).resolve().parents[3]
    python = Path(sys.executable)
    installed = python.with_name('MaaPetitBotDaemon.exe')
    if python.name.lower() in ('maapetitbotdaemon.exe', 'maapetitbotcore.exe') and installed.exists():
        return f'"{installed}" "{root / "launcher.py"}" daemon'
    pythonw = python.with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = python
    return f'"{pythonw}" "{root / "launcher.py"}" daemon'


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                command = launcher_path()
                if not command:
                    return False
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def remove_autostart() -> bool:
    return set_autostart(False)
