# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-folder 打包：同一套依赖产出内核与守护两个无窗口 exe。

用法（仓库根目录）：
    .venv\\Scripts\\pyinstaller.exe packaging\\MaaPetitBot.spec --noconfirm --clean
"""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821

import re
from runpy import run_path

version = run_path(str(ROOT / 'src/maapetit_bot/__init__.py'))['__version__']
changelog = ROOT / 'CHANGELOG.md'
entries = re.split(r'^## +', changelog.read_text(encoding='utf-8-sig'), flags=re.M)
if not any(entry.startswith(f'[{version}]') and entry.partition('\n')[2].strip() for entry in entries):
    raise SystemExit(f'请先在 CHANGELOG.md 填写 {version} 的更新日志')

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "pystray._win32",
    "botpy",
    "PIL._tkinter_finder",
]

a = Analysis(  # noqa: F821
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(ROOT / 'src/maapetit_bot/assets/avatar.png'), 'maapetit_bot/assets'),
        (str(ROOT / 'src/maapetit_bot/web/static'), 'maapetit_bot/web/static'),
        (str(changelog), '.'),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["matplotlib", "tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

core = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MaaPetitBotCore",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    icon=str(ROOT / 'src/maapetit_bot/assets/app.ico'),
    console=False,
    disable_windowed_traceback=False,
    uac_admin=True,
)

daemon = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MaaPetitBotDaemon",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    icon=str(ROOT / 'src/maapetit_bot/assets/app.ico'),
    console=False,
    disable_windowed_traceback=False,
    uac_admin=True,
)

coll = COLLECT(  # noqa: F821
    core,
    daemon,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MaaPetitBot",
)
