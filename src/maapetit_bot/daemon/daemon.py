"""守护进程：单实例互斥、常驻托盘、拉起/看护机器人内核、自启管理。

守护自身很轻：只做进程探测、托盘与内核看护，所有业务在内核进程里。
宿主退出后内核保留 5 分钟宽限，因此这里不在宿主消失时杀内核。
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

from .. import __version__, logging_setup, settings, util
from ..win32 import processes
from . import autostart
from .tray import Tray

MUTEX_NAME = "Local\\MaaPetitQQBotDaemon"
CREATE_NO_WINDOW = 0x08000000
PROBE_INTERVAL = 2.0
HOST_GRACE_SECONDS = 300


class SingleInstance:
    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self.handle = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.handle = kernel32.CreateMutexW(None, False, self.name)
        last_error = ctypes.get_last_error()
        if not self.handle:
            return False
        if last_error == 183:  # ERROR_ALREADY_EXISTS
            return False
        return True

    def release(self) -> None:
        if self.handle and sys.platform == "win32":
            try:
                ctypes.WinDLL("kernel32").CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None


class Daemon:
    def __init__(self) -> None:
        self.store = settings.ConfigStore()
        self.store.load()
        console = bool(sys.stdout and getattr(sys.stdout, "isatty", lambda: False)())
        self.log = logging_setup.setup_logging(
            "daemon", console=console, log_prefix="daemon"
        )
        self.log.info("守护启动 v%s（Python %s）", __version__, sys.version.split()[0])
        self.kernel: subprocess.Popen | None = None
        self.tray: Tray | None = None
        self._running = True
        suffix = ''
        override = os.environ.get('MAAPETIT_BOT_HOME')
        if override:
            import hashlib
            suffix = '-' + hashlib.sha256(str(Path(override).resolve()).casefold().encode('utf8')).hexdigest()[:12]
        self._mutex = SingleInstance(MUTEX_NAME + suffix)
        self._last_probe = 0.0
        self._last_heartbeat = 0.0
        self._kernel_started_at = 0.0
        self._startup_at = time.monotonic()
        self._host_absent_since: float | None = None
        self._kernel_owned_by_host = False
        self._bot_paused = False

    # ---------------------------------------------------------- 生命周期
    def run(self) -> int:
        if not self._mutex.acquire():
            self.log.info("守护已在运行：请求恢复机器人并打开控制台")
            try:
                (settings.data_dir() / "console.flag").write_text("1", encoding="utf-8")
            except OSError:
                pass
            return 0
        try:
            self._write_pid()
            # 清掉上次异常退出可能留下的退出信号，避免刚启动就自我退出
            try:
                (settings.data_dir() / "quit.flag").unlink(missing_ok=True)
            except OSError:
                pass
            if self.store.config.ui.autostart:
                if not autostart.is_autostart_enabled():
                    autostart.set_autostart(True)
            self._sync_tray()
            while self._running:
                if self._quit_requested():
                    self.log.info("收到完全退出请求（quit.flag）")
                    self.quit()
                    break
                if self._stop_bot_requested():
                    self.stop_bot()
                if self._resume_requested():
                    self.resume_bot()
                if self._console_requested():
                    self.open_console()
                self._follow_host()
                now = time.monotonic()
                if now - self._last_probe > 5:
                    self._last_probe = now
                    self._sync_tray()
                    if self.tray:
                        self.tray.refresh()
                if now - self._last_heartbeat > 10:
                    self._last_heartbeat = now
                    self._write_heartbeat()
                time.sleep(PROBE_INTERVAL)
        except KeyboardInterrupt:
            self.quit()
        except BaseException:
            self.log.exception("守护主循环异常，准备退出")
            raise
        finally:
            self.log.info("守护主循环结束，开始收尾")
            self._remove_heartbeat()
            self._stop_kernel()
            if self.tray:
                self.tray.stop()
            self._mutex.release()
            self._remove_pid()
        return 0

    def stop_bot(self) -> None:
        """只停机器人，保留守护与自启；MaaPetit 下次启动会自动恢复。"""
        self.log.info("收到停止机器人请求（保留守护与自启）")
        self._stop_kernel()
        self._kernel_owned_by_host = False
        # 宿主已退出时不必暂停，否则会挡住下次自动拉起
        self._bot_paused = processes.host_running()
        if self.tray:
            self.tray.refresh()

    def resume_bot(self) -> None:
        """清除暂停并拉起机器人；手动启动不要求宿主在跑。"""
        self._bot_paused = False
        self._host_absent_since = None
        if self.kernel is None or self.kernel.poll() is not None:
            self.log.info("收到启动请求，拉起机器人")
            self._start_kernel()
            self._kernel_owned_by_host = processes.host_running()
        if self.tray:
            self.tray.refresh()

    def quit(self) -> None:
        """托盘「退出插件」：停止内核 + 注销自启，MaaPetit 不受影响（FR-1.9）。"""
        self.log.info("用户从托盘退出插件")
        self._running = False
        autostart.remove_autostart()
        try:
            # 只改 autostart，且写前重读磁盘，绝不用启动时的旧快照覆盖新配置
            self.store.update(**{"ui.autostart": False})
        except Exception as exc:
            self.log.warning("更新自启开关失败：%s", exc)
        if self.tray:
            self.tray.stop()
        self._stop_kernel()

    # ---------------------------------------------------------- 外部退出信号
    @property
    def _pid_file(self) -> Path:
        return settings.data_dir() / "daemon.pid"

    def _write_pid(self) -> None:
        try:
            self._pid_file.write_text(str(os.getpid()), encoding="utf-8")
        except OSError:
            pass

    def _remove_pid(self) -> None:
        try:
            self._pid_file.unlink(missing_ok=True)
        except OSError:
            pass

    def _write_heartbeat(self) -> None:
        """写心跳文件：出问题时能判断守护是何时、哪一步停的。"""
        try:
            payload = f"{os.getpid()} {time.time():.0f}"
            (settings.data_dir() / "daemon.heartbeat").write_text(payload, encoding="utf-8")
        except OSError:
            pass

    def _remove_heartbeat(self) -> None:
        try:
            (settings.data_dir() / "daemon.heartbeat").unlink(missing_ok=True)
        except OSError:
            pass

    def _stop_bot_requested(self) -> bool:
        flag = settings.data_dir() / "stop_bot.flag"
        if not flag.exists():
            return False
        try:
            flag.unlink(missing_ok=True)
        except OSError:
            pass
        return True

    def _console_requested(self) -> bool:
        flag = settings.data_dir() / "console.flag"
        if not flag.exists():
            return False
        try:
            flag.unlink(missing_ok=True)
        except OSError:
            pass
        return True

    def _resume_requested(self) -> bool:
        flag = settings.data_dir() / "resume_bot.flag"
        if not flag.exists():
            return False
        try:
            flag.unlink(missing_ok=True)
        except OSError:
            pass
        return True

    def _quit_requested(self) -> bool:
        flag = settings.data_dir() / "quit.flag"
        if not flag.exists():
            return False
        try:
            flag.unlink(missing_ok=True)
        except OSError:
            pass
        return True

    def _sync_tray(self) -> None:
        """托盘显隐策略：默认常驻；开启「随宿主显隐」后只在 MaaPetit 运行时显示。"""
        try:
            cfg = self.store.load()
            want = cfg.ui.tray_enabled and (
                not cfg.ui.tray_follow_host or processes.host_running()
            )
        except Exception:
            return
        if want and self.tray is None:
            if getattr(self, "_tray_failed", False):
                return
            try:
                tray = Tray(
                    on_exit=self.quit,
                    on_open_console=self.open_console,
                    on_start_bot=self.resume_bot,
                    on_stop_bot=self.stop_bot,
                )
                started = tray.start()
            except Exception as exc:
                self._tray_failed = True
                self.log.warning("托盘创建失败，守护以纯后台方式运行：%s", exc)
                return
            if started:
                self.tray = tray
                self.log.info("托盘图标已显示")
            else:
                self._tray_failed = True
                self.log.warning("托盘不可用，守护以纯后台方式运行")
        elif not want and self.tray is not None:
            self.tray.stop()
            self.tray = None
            self.log.info("已关闭托盘，图标已隐藏（开始菜单仍可控制）")

    # ---------------------------------------------------------- 跟随宿主
    def _follow_host(self) -> None:
        """MaaPetit 启动 → 自动拉起内核；宿主退出 5 分钟后停止内核。"""
        host_alive = processes.host_running()
        now = time.monotonic()
        setup_done = self.store.config.setup_done

        if self._bot_paused:
            if host_alive:
                if self.kernel is not None:
                    self._stop_kernel()
                    self._kernel_owned_by_host = False
                return
            # 宿主已退出：解除暂停，下次启动 MaaPetit 时自动拉起
            self._bot_paused = False
            self.log.info("MaaPetit 已退出，解除暂停；下次启动会自动拉起")

        if host_alive:
            self._host_absent_since = None
            if self.kernel is None or self.kernel.poll() is not None:
                if self.kernel is not None:
                    self.log.warning("内核已退出，检测到宿主仍在，重新拉起")
                    self.kernel = None
                self._start_kernel()
                self._kernel_owned_by_host = True
                self.log.info("检测到 MaaPetit，已自动拉起机器人")
            return

        # 宿主不在：首次安装还没完成向导时，先给 15 分钟准备窗口
        if self.kernel is None and not setup_done and now - self._startup_at < 900:
            self._start_kernel()
            self._kernel_owned_by_host = False
            self.log.info("尚未完成初始化，先拉起控制台")
            return

        if self.kernel is not None and self._kernel_owned_by_host:
            if self._host_absent_since is None:
                self._host_absent_since = now
                self.log.info("MaaPetit 已退出，%s 分钟后停止机器人", HOST_GRACE_SECONDS // 60)
            elif now - self._host_absent_since >= HOST_GRACE_SECONDS:
                self.log.info("等待超时，停止机器人内核")
                self._stop_kernel()
                self._kernel_owned_by_host = False
        elif self.kernel is not None and self.kernel.poll() is not None:
            self.kernel = None

    def open_console(self) -> None:
        """托盘/快捷方式「打开控制台」：内核没跑就先拉起，等端口就绪再开浏览器。"""
        if self.kernel is None or self.kernel.poll() is not None:
            self._start_kernel()
            self._kernel_owned_by_host = False
        import socket

        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            try:
                port = settings.port_file().read_text(encoding="utf-8").strip()
            except OSError:
                port = ""
            if port.isdigit():
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.settimeout(0.3)
                    if sock.connect_ex(("127.0.0.1", int(port))) == 0:
                        break
            time.sleep(0.4)
        Tray.open_console()

    # ---------------------------------------------------------- 内核看护
    def _kernel_command(self) -> list[str]:
        if getattr(sys, "frozen", False):
            core = Path(sys.executable).with_name("MaaPetitBotCore.exe")
            return [str(core if core.exists() else sys.executable), "serve"]
        root = Path(__file__).resolve().parents[3]
        core = Path(sys.executable).with_name('MaaPetitBotCore.exe')
        if Path(sys.executable).name.lower() == 'maapetitbotdaemon.exe' and core.is_file():
            return [str(core), str(root / 'launcher.py'), 'serve']
        return [sys.executable, "-m", "maapetit_bot", "serve"]

    def _start_kernel(self) -> None:
        cmd = self._kernel_command()
        env = os.environ.copy()
        # 子进程 cwd 会切到安装目录：相对路径的测试用 home 必须先转绝对，否则会写到别处
        if env.get("MAAPETIT_BOT_HOME"):
            env["MAAPETIT_BOT_HOME"] = str(Path(env["MAAPETIT_BOT_HOME"]).resolve())
        if not getattr(sys, "frozen", False):
            root = Path(__file__).resolve().parents[3]
            env["PYTHONPATH"] = str(root / "src") + os.pathsep + env.get("PYTHONPATH", "")
            cwd = str(root)
        else:
            cwd = str(Path(sys.executable).parent)
        out = settings.logs_dir() / "kernel-stdout.log"
        try:
            self.kernel = subprocess.Popen(
                cmd,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=open(out, "a", encoding="utf-8", errors="replace"),
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            self._kernel_started_at = time.monotonic()
            self.log.info("机器人内核已拉起 PID=%s", self.kernel.pid)
        except Exception as exc:
            self.log.warning("内核启动失败：%s", exc)
            self.kernel = None

    def _watch_kernel(self) -> None:
        if self.kernel is None:
            if self._running:
                self._start_kernel()
            return
        code = self.kernel.poll()
        if code is None:
            return
        self.log.warning("内核退出（code=%s），2 秒后重启", code)
        self.kernel = None
        time.sleep(2)
        if self._running:
            self._start_kernel()

    def _stop_kernel(self) -> None:
        if self.kernel is None:
            return
        proc = self.kernel
        self.kernel = None
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self.log.info("机器人内核已停止")
        except Exception:
            pass

    # ---------------------------------------------------------- 调试
    def status(self) -> dict[str, object]:
        try:
            import json

            return json.loads((settings.data_dir() / "status.json").read_text(encoding="utf-8"))
        except Exception:
            return {"host_alive": processes.host_running(), "at": util.now_local().isoformat()}


def run_daemon(
    no_tray: bool = False,
    force_tray: bool = False,
    tray_follow: bool | None = None,
) -> int:
    daemon = Daemon()
    updates: dict[str, object] = {}
    # 安装器传了托盘相关参数时，同时确保托盘开关是打开的
    if no_tray or force_tray or tray_follow is not None:
        updates["ui.tray_enabled"] = not no_tray
    if tray_follow is not None:
        updates["ui.tray_follow_host"] = tray_follow
    if updates:
        try:
            daemon.store.update(**updates)
        except Exception:
            pass
    _install_crash_handlers(daemon.log)
    try:
        return daemon.run()
    except BaseException:
        daemon.log.exception("守护异常退出，上报堆栈")
        return 1


def _install_crash_handlers(log) -> None:
    """把未捕获异常与 native 崩溃都落到日志，避免「进程悄悄消失」。"""
    import faulthandler
    import threading

    try:
        crash_file = open(settings.logs_dir() / "daemon-crash.log", "a", encoding="utf-8")
        faulthandler.enable(crash_file, all_threads=True)
    except Exception:
        pass

    def hook(exc_type, exc, tb):
        try:
            log.error("未捕获异常", exc_info=(exc_type, exc, tb))
        except Exception:
            pass

    def thread_hook(args) -> None:
        try:
            name = getattr(getattr(args, "thread", None), "name", "?")
            log.error(
                "线程 %s 未捕获异常", name,
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
        except Exception:
            pass

    sys.excepthook = hook
    threading.excepthook = thread_hook
