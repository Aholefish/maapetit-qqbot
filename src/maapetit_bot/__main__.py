"""命令行入口。

    python -m maapetit_bot serve       # 机器人内核（常驻）
    python -m maapetit_bot daemon      # 守护 + 托盘
    python -m maapetit_bot ask 在干啥   # 单次指令（本地打印，不发 QQ）
    python -m maapetit_bot doctor      # 数据源自检
    python -m maapetit_bot report 7    # 生成周报文字
    python -m maapetit_bot setup --host E:\\buff\\maapetit --appid 102xx --secret xxx
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from . import __version__, settings


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = argparse.ArgumentParser(prog="maapetit_bot", description="MaaPetit QQ 助手")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="运行机器人内核")
    p_serve.add_argument("--mock", action="store_true", help="QQ 走本地 mock（不发网络）")

    p_daemon = sub.add_parser("daemon", help="运行守护进程与托盘")
    p_daemon.add_argument("--no-tray", action="store_true", help="纯后台运行，不显示托盘图标")
    p_daemon.add_argument("--tray", action="store_true", help="强制显示托盘图标")
    p_daemon.add_argument("--tray-follow", action="store_true", help="托盘图标随 MaaPetit 显隐")
    p_daemon.add_argument("--tray-always", action="store_true", help="托盘图标始终常驻")

    sub.add_parser("start", help="启动机器人（守护未运行则先启动守护）")
    sub.add_parser("console", help="确保守护已启动，并打开本机控制台")
    sub.add_parser("stop", help="只停止机器人，保留守护与自启（MaaPetit 再启动会自动恢复）")
    sub.add_parser("quit", help="完全退出插件并注销自启")

    p_ask = sub.add_parser("ask", help="单次指令，本地打印")
    p_ask.add_argument("text", nargs="+")
    p_ask.add_argument("--save-images", default="")

    sub.add_parser("doctor", help="数据源自检")

    p_report = sub.add_parser("report", help="生成报表")
    p_report.add_argument("days", nargs="?", type=int, default=1)
    p_report.add_argument("--save", default="")

    p_setup = sub.add_parser("setup", help="命令行初始化")
    p_setup.add_argument("--host", default="")
    p_setup.add_argument("--appid", default="")
    p_setup.add_argument("--secret", default="")
    p_setup.add_argument("--token", default="")
    p_setup.add_argument("--whitelist", default="")

    args = parser.parse_args(argv)
    command = args.command or _default_command()

    if command == "daemon":
        from .daemon.daemon import run_daemon

        tray_follow = True if args.tray_follow else (False if args.tray_always else None)
        return run_daemon(
            no_tray=args.no_tray, force_tray=args.tray, tray_follow=tray_follow
        )

    if command == "start":
        return _start()

    if command == "stop":
        return _stop_bot()

    if command == "quit":
        return _quit()

    if command == "console":
        return _open_console()

    if command == "ask":
        return asyncio.run(_ask(" ".join(args.text), args.save_images))

    if command == "doctor":
        return _doctor()

    if command == "report":
        return asyncio.run(_report(args.days, args.save))

    if command == "setup":
        return _setup(args)

    from .core.service import Kernel

    kernel = Kernel(force_mock=getattr(args, "mock", False))
    try:
        asyncio.run(kernel.run())
    except KeyboardInterrupt:
        pass
    return 0


def _default_command() -> str:
    """双击 exe 时的默认动作：守护 exe 启动守护，内核 exe 启动内核。"""
    name = Path(sys.executable).name.lower()
    if "daemon" in name:
        return "daemon"
    return "serve"


def _read_port() -> str:
    try:
        return settings.port_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _port_alive(port: str) -> bool:
    if not port.isdigit():
        return False
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", int(port))) == 0


def _spawn_daemon() -> None:
    import subprocess

    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "daemon"]
    else:
        root = Path(__file__).resolve().parents[2]
        python = sys.executable
        pythonw = Path(python).with_name("pythonw.exe")
        cmd = [str(pythonw if pythonw.exists() else python), str(root / "launcher.py"), "daemon"]
    flags = 0x08000000 if sys.platform == "win32" else 0
    try:
        subprocess.Popen(cmd, creationflags=flags, cwd=str(settings.app_home().parent))
    except Exception:
        pass


def _daemon_alive() -> bool:
    try:
        pid = int((settings.data_dir() / "daemon.pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    try:
        import psutil

        return psutil.pid_exists(pid)
    except Exception:
        return False


def _start() -> int:
    """开始菜单「启动」：恢复机器人，并把「登录自启」重新装回去。"""
    import time

    try:
        from .daemon import autostart

        settings.ConfigStore().update(**{"ui.autostart": True})
        autostart.set_autostart(True)
    except Exception:
        pass

    if _daemon_alive():
        try:
            (settings.data_dir() / "resume_bot.flag").write_text("1", encoding="utf-8")
        except OSError:
            pass
    else:
        _spawn_daemon()
    deadline = time.time() + 20
    while time.time() < deadline:
        if _port_alive(_read_port()):
            break
        time.sleep(0.5)
    print("机器人已启动" if _port_alive(_read_port()) else "已请求启动，请查看托盘或控制台")
    return 0


def _open_console() -> int:
    """开始菜单「打开控制台」：没启动就先拉起守护，等端口就绪再开浏览器。"""
    import time

    from .daemon.tray import Tray

    try:
        (settings.data_dir() / "console.flag").write_text("1", encoding="utf-8")
    except OSError:
        pass
    if not _daemon_alive():
        _spawn_daemon()
    deadline = time.time() + 25
    while time.time() < deadline:
        if _port_alive(_read_port()):
            break
        time.sleep(0.5)
    if _port_alive(_read_port()):
        Tray.open_console()
    return 0


async def _ask(text: str, save_images: str = "") -> int:
    from .core.service import Kernel

    kernel = Kernel(force_mock=True)
    kernel.events.seed()
    reply = await kernel.handle_text(text)
    print(reply.text)
    if reply.images:
        target = Path(save_images) if save_images else settings.cache_dir() / "cli-images"
        target.mkdir(parents=True, exist_ok=True)
        for index, data in enumerate(reply.images, start=1):
            suffix = "png" if data[:4] == b"\x89PNG" else "jpg"
            path = target / f"reply-{index}.{suffix}"
            path.write_bytes(data)
            print(f"\n[已保存图片] {path}")
    return 0


def _stop_bot() -> int:
    """只停止机器人内核，守护继续在后台等待 MaaPetit 下次启动。"""
    import time

    flag = settings.data_dir() / "stop_bot.flag"
    try:
        flag.write_text("1", encoding="utf-8")
    except OSError as exc:
        print(f"写入停止信号失败：{exc}")
        return 1
    print("已请求停止机器人（守护保留，MaaPetit 再启动会自动拉起）…")
    try:
        import psutil
    except Exception:
        psutil = None  # type: ignore[assignment]

    def kernels():
        if psutil is None:
            return []
        found = []
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if proc.pid == os.getpid():
                    continue
                name = (proc.info.get("name") or "").lower()
                cmdline = " ".join(proc.info.get("cmdline") or []).lower()
                if name == "maapetitbotcore.exe" or ("maapetit_bot" in cmdline and "serve" in cmdline):
                    found.append(proc)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return found

    deadline = time.time() + 6
    while time.time() < deadline:
        if not kernels():
            break
        time.sleep(0.4)
    for proc in kernels():
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        for path in (settings.port_file(), settings.data_dir() / "status.json"):
            path.unlink(missing_ok=True)
    except OSError:
        pass
    print("机器人已停止；托盘/守护仍在，开 MaaPetit 会自动恢复。")
    return 0


def _quit() -> int:
    """写入 quit.flag 让守护自行退出；超时后兜底结束本插件的残留进程。"""
    import time

    flag = settings.data_dir() / "quit.flag"
    try:
        flag.write_text("1", encoding="utf-8")
    except OSError as exc:
        print(f"写入退出信号失败：{exc}")
        return 1
    print("已请求退出，等待守护与内核收尾…")
    try:
        import psutil
    except Exception:
        psutil = None  # type: ignore[assignment]

    def our_processes():
        if psutil is None:
            return []
        found = []
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if proc.pid == os.getpid():
                    continue
                name = (proc.info.get("name") or "").lower()
                cmdline = " ".join(proc.info.get("cmdline") or []).lower()
                is_kernel = "maapetit_bot" in cmdline and ("serve" in cmdline or "daemon" in cmdline)
                is_launcher = "launcher.py" in cmdline and ("serve" in cmdline or "daemon" in cmdline)
                if name.startswith("maapetitbot") or is_kernel or is_launcher:
                    found.append(proc)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return found

    deadline = time.time() + 8
    while time.time() < deadline:
        procs = our_processes()
        if not procs:
            break
        time.sleep(0.4)
    leftovers = [p for p in our_processes() if p.is_running()]
    for proc in leftovers:
        try:
            proc.terminate()
        except Exception:
            pass
    time.sleep(0.6)
    for proc in leftovers:
        try:
            if proc.is_running():
                proc.kill()
        except Exception:
            pass
    for path in (settings.port_file(), settings.data_dir() / "status.json", flag):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    try:
        from .daemon.autostart import set_autostart

        set_autostart(False)
    except Exception:
        pass
    print("已完全退出插件并注销自启。MaaPetit 不受影响。" if not leftovers else "已强制结束残留进程并注销自启。")
    return 0


def _doctor() -> int:
    from .sources import (
        EventStream,
        HistoryIndex,
        HostConfigSource,
        PerfSource,
        ShotsSource,
        SourceHub,
        StatsSource,
    )

    store = settings.ConfigStore()
    cfg = store.load()
    print(f"MaaPetit QQ 助手 v{__version__}")
    print(f"宿主路径：{cfg.host_path or '（未配置）'}")
    valid, detail = settings.validate_host_path(cfg.host_path)
    print(f"路径校验：{'通过' if valid else '失败'} · {detail}")
    hub = SourceHub(cfg.host_path or ".")
    events = EventStream(hub)
    seeded = events.seed()
    from .sources.runtime import read_runtime
    from .win32.processes import host_processes
    from datetime import datetime
    hosts = host_processes()
    if len(hosts) == 1:
        run = read_runtime(hub, hosts[0], datetime.now().astimezone())
        print(f'自动流状态：{run.phase} · 任务编号 {run.ids} · 结果 {run.outcome or "—"}')
    else:
        print('自动流状态：无法确定唯一宿主')
    StatsSource(hub).load()
    HostConfigSource(hub).load()
    ShotsSource(hub).latest()
    PerfSource(hub).records()
    HistoryIndex(hub, PerfSource(hub)).days(3)
    print(f"事件播种：{seeded} 条（缓冲 {len(events.ring)}）")
    for item in hub.health():
        mark = "✓" if item.ok else "✗"
        print(f"  {mark} {item.label}: {item.detail}")
    print(f"QQ 凭据：{'已填写' if cfg.qq.configured else '未填写（mock 模式）'}")
    print(f"白名单：{len(cfg.whitelist)} 条")
    return 0 if valid else 1


async def _report(days: int, save: str) -> int:
    from .core.service import Kernel
    from .render import cards

    kernel = Kernel(force_mock=True)
    kernel.events.seed()
    days = 7 if days >= 7 else 1
    report = kernel.history.report(days)
    text = cards.report_card(report, "周报" if days == 7 else "日报")
    print(text)
    return 0


def _setup(args) -> int:
    store = settings.ConfigStore()
    cfg = store.load()
    if args.host:
        args.host = settings.normalize_host_path(args.host)
        ok, detail = settings.validate_host_path(args.host)
        print(f"路径校验：{'通过' if ok else '失败'} · {detail}")
        if not ok:
            return 1
        cfg.host_path = args.host
    if args.appid:
        cfg.qq.appid = args.appid
    if args.secret:
        cfg.qq.set_secret(args.secret)
    if args.token:
        cfg.qq.token = args.token
    for entry in (args.whitelist or "").split(","):
        entry = entry.strip()
        if entry:
            cfg.add_whitelist(entry)
    cfg.setup_done = True
    store.save(cfg)
    print(f"已保存到 {store.path}")
    print(f"白名单：{len(cfg.whitelist)} 条 · QQ 凭据：{'已加密保存' if cfg.qq.secret else '未填写'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
