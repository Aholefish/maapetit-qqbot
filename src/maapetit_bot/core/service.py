"""机器人内核：单进程内跑事件轮询、指令引擎、QQ 网关、告警与 Web 控制台。

宿主检测（HostGate）：
- 检测到 MaaPetit.exe 才连接 QQ 网关；
- 宿主退出后保留 5 分钟等待重启，仍无宿主则断开 QQ，内核继续常驻以服务控制台。
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import signal
import socket
import sys
from datetime import datetime
from pathlib import Path

from .. import __version__, logging_setup, settings, util
from ..core.alerts import AlertEngine
from ..core.engine import CommandEngine
from ..core.shots import ShotService
from ..core.state import LiveState
from ..platform.qq import QQService
from ..sources import (
    EventStream,
    HistoryIndex,
    HostConfigSource,
    PerfSource,
    ShotsSource,
    SourceHub,
    StatsSource,
)
from ..web.app import WebConsole

HOST_GRACE_SECONDS = 300


class Kernel:
    def __init__(self, force_mock: bool = False) -> None:
        self.store = ConfigStoreSingleton.get()
        self.cfg = self.store.load()
        console = bool(sys.stdout and getattr(sys.stdout, "isatty", lambda: False)())
        logging_setup.setup_logging(
            "bot",
            console=console,
            extra_secrets=(self.cfg.qq.secret, self.cfg.qq.token),
            log_dir=settings.logs_dir(),
            log_prefix="bot",
        )
        self.log = logging_setup.setup_logging("bot")
        self.log.info("MaaPetit QQ 助手 v%s 启动（Python %s）", __version__, sys.version.split()[0])
        self.force_mock = force_mock
        self.port = 0
        self._stop = asyncio.Event()
        self._server = None
        self._qq_running = False
        self._absent_since: datetime | None = None
        self.started_at = util.now_local()
        self._build_pipeline()
        self.web = WebConsole(self)

    # ---------------------------------------------------------- 组装
    def _build_pipeline(self) -> None:
        self.cfg = self.store.config
        self.hub = SourceHub(self.cfg.host_path or ".")
        self.events = EventStream(self.hub)
        self.perf = PerfSource(self.hub)
        self.stats = StatsSource(self.hub)
        self.hostcfg = HostConfigSource(self.hub)
        self.shots_src = ShotsSource(self.hub)
        self.history = HistoryIndex(self.hub, self.perf, ledger=self.stats.ledger)
        self.state = LiveState(self.hub, self.events, self.perf, self.stats, self.hostcfg, self.history)
        self.shots = ShotService(self.hub, self.events, self.shots_src, lambda: self.store.snapshot())
        self.shots.slow_link = lambda: self.qq.slow_link()
        self.engine = CommandEngine(
            self.hub,
            self.events,
            self.perf,
            self.stats,
            self.hostcfg,
            self.history,
            self.state,
            self.shots,
            lambda: self.store.snapshot(),
        )
        self.qq = QQService(
            lambda: self.store.snapshot(),
            self.handle_text,
            self.log,
            mock=self.force_mock,
            on_pair=self.pair_openid,
        )
        self.alerts = AlertEngine(
            self.state,
            self.events,
            self.perf,
            self.history,
            lambda: self.store.snapshot(),
            send=self.qq.broadcast,
            shots=self.shots,
            config_store=self.store,
            daily_sender=self.qq.broadcast,
            radiant_sender=self.qq.broadcast,
            round_reply=self.engine._fishing_round,
        )
        if getattr(self, "web", None):
            self.web.kernel = self

    async def rebuild(self) -> dict[str, object]:
        """配置变更后重建数据源与网关（向导保存、宿主路径修改）。"""
        await self.alerts.cancel_checks()
        was_running = self._qq_running
        await self.qq.stop()
        self._qq_running = False
        self._build_pipeline()
        self.events.seed()
        self.alerts.seed_existing_session()
        self.engine.schedule.restore()
        self.state.snapshot(max_age=0)
        self.shots_src.latest()
        self.state.invalidate()
        if was_running:
            await self.qq.start()
            self._qq_running = True
        return {"ok": True, "sources": [h.as_dict() for h in self.hub.health()]}

    def pair_openid(self, openid: str) -> bool:
        """一次性配对：把第一条私聊的 openid 加入白名单，并关闭自动配对。"""
        cfg = self.store.snapshot()
        added = cfg.add_whitelist("openid:" + openid)
        cfg.qq.auto_pair = False
        self.store.save(cfg)
        self.log.info("已把 openid=%s 加入白名单（自动配对仅生效一次）", openid)
        return added or cfg.is_allowed(openid=openid)

    # ---------------------------------------------------------- 对外
    async def handle_text(self, text: str, conv_id: str = "web") -> object:
        reply = await self.engine.handle(text, conv_id)
        self.log.info("指令 %r → %s (%.2f)", text[:40], reply.intent, reply.confidence)
        return reply

    async def send_text(self, text: str) -> object:
        return await self.handle_text(text, conv_id="console")

    # ---------------------------------------------------------- 生命周期
    async def start(self) -> None:
        self.events.seed()
        self.alerts.seed_existing_session()
        self.engine.schedule.restore()
        self._pick_port()
        self.web.prepare()
        if not self.cfg.host_path:
            self.log.warning("尚未配置 MaaPetit 路径，控制台引导初始化")
        self._server = await self.web.serve()
        self.log.info("控制台：http://127.0.0.1:%s/", self.port)
        if not self.cfg.setup_done:
            self._open_wizard()
        self._write_status()

    def _open_wizard(self) -> None:
        """首次启动自动打开初始化向导（PRD FR-5）。"""
        if __import__("os").environ.get("MAAPETIT_BOT_NO_BROWSER"):
            return
        import threading
        import webbrowser

        url = f"http://127.0.0.1:{self.port}/wizard"

        def _open() -> None:
            try:
                webbrowser.open(url)
            except Exception:
                pass

        threading.Thread(target=_open, daemon=True).start()

    async def run(self) -> None:
        if not self._acquire_mutex():
            self.log.warning("已有内核实例在运行，本次启动退出（避免重复回复）")
            return
        await self.start()
        tasks = [
            asyncio.create_task(self._poll_loop(), name="poll"),
            asyncio.create_task(self._scheduled_stop_loop(), name="scheduled-stop"),
            asyncio.create_task(self._alert_loop(), name="alerts"),
            asyncio.create_task(self._host_gate_loop(), name="host-gate"),
            asyncio.create_task(self._housekeeping(), name="housekeeping"),
        ]
        self._install_signals()
        await self._stop.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.shutdown()

    def request_stop(self) -> None:
        self._stop.set()

    async def shutdown(self) -> None:
        await self.alerts.cancel_checks()
        self.log.info("正在退出内核…")
        try:
            await self.qq.stop()
        except Exception:
            pass
        if self._server:
            self._server.should_exit = True
            try:
                await self._server.shutdown()
            except Exception:
                pass
        try:
            settings.port_file().unlink(missing_ok=True)
        except OSError:
            pass
        try:
            (settings.data_dir() / "status.json").unlink(missing_ok=True)
        except OSError:
            pass
        if self._mutex_owned and self._mutex_handle and sys.platform == 'win32':
            import ctypes
            ctypes.WinDLL('kernel32').CloseHandle(self._mutex_handle)
            self._mutex_handle = None
            self._mutex_owned = False

    # ---------------------------------------------------------- 宿主门禁
    async def _host_gate_loop(self) -> None:
        while not self._stop.is_set():
            try:
                alive = (await asyncio.to_thread(self.state.snapshot)).host_status.phase != 'offline'
                if alive:
                    self._absent_since = None
                    if not self._qq_running and self.cfg.qq.enabled:
                        await self.qq.start()
                        self._qq_running = True
                        self.state.qq_connected = self.qq.status.connected
                        self.log.info("检测到 MaaPetit，QQ 网关已启动（%s）", self.qq.status.mode)
                else:
                    if self._absent_since is None:
                        self._absent_since = util.now_local()
                    idle = (util.now_local() - self._absent_since).total_seconds()
                    if self._qq_running and idle >= HOST_GRACE_SECONDS:
                        await self.qq.stop()
                        self._qq_running = False
                        self.state.qq_connected = False
                        self.log.info("宿主已退出 %s 分钟，QQ 网关已停止", HOST_GRACE_SECONDS // 60)
                self._write_status()
            except Exception as exc:
                self.log.warning("宿主门禁异常：%s", exc)
            await self._sleep(2)

    # ---------------------------------------------------------- 循环
    async def _poll_loop(self) -> None:
        while not self._stop.is_set():
            try:
                new_events = await asyncio.to_thread(self.events.poll)
                self.state.qq_connected = self.qq.status.connected
                snap = await asyncio.to_thread(self.state.snapshot, 0)
                transitions = self.state.observe(snap)
                if transitions:
                    await self.alerts.handle_runtime_transitions(transitions)
                if new_events:
                    self.state.invalidate()
                    self.history.invalidate()
                    await self.alerts.handle_new_events(new_events, snapshot=snap)
                await self.alerts.observe_run(snap)
                self._write_status()
            except Exception as exc:
                self.log.warning("事件轮询异常：%s", exc)
            await self._sleep(1)

    async def _scheduled_stop_loop(self) -> None:
        pending_notice = None
        while not self._stop.is_set():
            try:
                notice = await self.engine.tick_schedule()
                if notice:
                    self.log.info('预约结果：%s', notice[1])
                    pending_notice = notice
                if pending_notice and self.qq.status.connected and self.qq.status.mode == 'botpy':
                    owner, text = pending_notice
                    pending_notice = None
                    if self.store.snapshot().is_allowed(openid=owner):
                        if not await self.qq._active_send(owner, text, 1):
                            self.log.warning('定时停止结果未确认送达，不重发快捷键。')
            except Exception as exc:
                self.log.warning("定时停止检查异常：%s", exc)
            await self._sleep(1)

    async def _alert_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.alerts.tick()
            except Exception as exc:
                self.log.warning("告警检查异常：%s", exc)
            await self._sleep(5)

    async def _housekeeping(self) -> None:
        from ..render.screenshot import cleanup_shots

        while not self._stop.is_set():
            try:
                cleanup_shots(settings.shots_dir(), 24)
                self._trim_logs()
            except Exception:
                pass
            await self._sleep(3600)

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    # ---------------------------------------------------------- 端口与状态
    def _pick_port(self) -> None:
        for _ in range(12):
            port = secrets.randbelow(9000) + 18000
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                try:
                    sock.bind(("127.0.0.1", port))
                except OSError:
                    continue
            self.port = port
            try:
                settings.port_file().write_text(str(port), encoding="utf-8")
            except OSError:
                pass
            return
        self.port = 18080

    def _write_status(self) -> None:
        try:
            snap = self.state.snapshot()
            payload = {
                "pid": os.getpid(),
                "version": __version__,
                "started_at": self.started_at.strftime("%Y-%m-%d %H:%M:%S"),
                "port": self.port,
                "host_alive": snap.host_alive,
                "qq_connected": self.qq.status.connected,
                "qq_mode": self.qq.status.mode,
                "task": snap.current_label or {'running': '运行中', 'preparing': '准备中', 'paused': '已暂停', 'stopping': '停止中'}.get(snap.host_status.phase, ''),
                "task_phase": snap.host_status.phase,
                "task_reason": snap.host_status.reason,
                "mock": self.force_mock,
            }
            (settings.data_dir() / "status.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:
            pass

    def _trim_logs(self) -> None:
        retention = self.store.config.ui.log_retention_days
        cutoff = util.now_local().timestamp() - retention * 86400
        patterns = ("bot-*.log*", "daemon-*.log*", "kernel-stdout.log")
        for pattern in patterns:
            for path in settings.logs_dir().glob(pattern):
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink(missing_ok=True)
                except OSError:
                    continue

    def _acquire_mutex(self) -> bool:
        self._mutex_handle = None
        self._mutex_owned = False
        if sys.platform != "win32":
            return True
        import ctypes

        override = os.environ.get('MAAPETIT_BOT_HOME')
        suffix = ''
        if override:
            import hashlib
            suffix = '-' + hashlib.sha256(str(Path(override).resolve()).casefold().encode('utf8')).hexdigest()[:12]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateMutexW(None, False, "Local\\MaaPetitQQBotKernel" + suffix)
        last_error = ctypes.get_last_error()
        if not handle:
            return True
        self._mutex_handle = handle
        self._mutex_owned = last_error != 183
        return self._mutex_owned

    def _install_signals(self) -> None:
        try:
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, self.request_stop)
                except (NotImplementedError, RuntimeError):
                    signal.signal(sig, lambda *_: self.request_stop())
        except Exception:
            pass


class ConfigStoreSingleton:
    _instance: settings.ConfigStore | None = None

    @classmethod
    def get(cls) -> settings.ConfigStore:
        if cls._instance is None:
            cls._instance = settings.ConfigStore()
            cls._instance.load()
        return cls._instance
