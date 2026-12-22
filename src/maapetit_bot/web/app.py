"""本机 Web 控制台（FastAPI + 原生 HTML/JS）。

仅绑定 127.0.0.1，随机高位端口写入 ``port.txt``；所有页面与 API 使用本地会话 Cookie。
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import sys
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from .. import __version__, settings, util
from ..core import router as router_mod
from ..render import cards
from ..sources.events import action_label
from . import templates

COOKIE_NAME = "mpq_session"


class WebConsole:
    def __init__(self, kernel) -> None:
        self.kernel = kernel
        self.token = ""
        self._server: uvicorn.Server | None = None
        self._server_task: asyncio.Task | None = None
        self.app = self._build()

    # ---------------------------------------------------------- 启动
    def prepare(self) -> None:
        cfg = self.kernel.store.config
        if not cfg.session_token:
            cfg.session_token = secrets.token_urlsafe(24)
            self.kernel.store.save(cfg)
        self.token = cfg.session_token

    async def serve(self) -> uvicorn.Server:
        """启动本机控制台；端口被占用时自动换端口重试，并保留 task 引用防止被回收。"""
        for attempt in range(3):
            if attempt:
                self.kernel._pick_port()
            config = uvicorn.Config(
                self.app,
                host="127.0.0.1",
                port=self.kernel.port,
                log_level="warning",
                access_log=False,
                loop="asyncio",
            )
            server = uvicorn.Server(config)
            self._server = server
            self._server_task = asyncio.create_task(server.serve(), name="web-console")
            for _ in range(60):
                if server.started:
                    return server
                if self._server_task.done():
                    break
                await asyncio.sleep(0.1)
            server.should_exit = True
            try:
                await self._server_task
            except Exception:
                pass
            logging.getLogger("bot").warning("控制台端口 %s 启动失败，换端口重试", self.kernel.port)
        return self._server

    # ---------------------------------------------------------- 路由
    def _build(self) -> FastAPI:
        app = FastAPI(title="MaaPetit QQ Bot Console", docs_url=None, redoc_url=None)
        console = self

        @app.middleware("http")
        async def auth(request: Request, call_next):
            path = request.url.path
            if path == "/healthz":
                return await call_next(request)
            cookie = request.cookies.get(COOKIE_NAME)
            if path.startswith("/api"):
                if cookie != console.token:
                    return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
                return await call_next(request)
            response = await call_next(request)
            if cookie != console.token:
                response.set_cookie(COOKIE_NAME, console.token, httponly=True, samesite="lax")
            return response

        from ..core.updates import UpdateChecker, history as release_history, RELEASES
        update_checker = UpdateChecker()

        def channel():
            from ..core.updates import version_key
            selected = console.kernel.store.snapshot().ui.update_channel
            if selected in ('stable', 'beta'):
                return selected
            return 'beta' if version_key(__version__)[3] < 3 else 'stable'

        @app.post('/api/control/start')
        async def api_control_start():
            reply = await console.kernel.engine._remote_start('console', local=True)
            return {'ok': reply.text.startswith('已确认宿主开始任务'), 'detail': reply.text}

        @app.post('/api/control/stop')
        async def api_control_stop():
            engine = console.kernel.engine
            from ..core.router import Route
            reply = await engine._stop('console', Route(intent='stop', confidence=1, raw='/停止'), local=True)
            confirmed = reply.text == '已确认宿主任务已停止。'
            return {'ok': confirmed, 'detail': reply.text}

        @app.get('/api/updates')
        async def updates():
            return {'current': __version__, 'history': release_history(), 'url': RELEASES, 'channel': channel()}

        @app.post('/api/updates/channel')
        async def save_channel(payload: dict):
            selected = payload.get('channel')
            if selected not in ('stable', 'beta'):
                return JSONResponse({'error': '无效的更新渠道'}, status_code=400)
            console.kernel.store.update(**{'ui.update_channel': selected})
            return {'channel': selected}

        @app.post('/api/updates/check')
        async def check_updates(force: bool = False):
            return await update_checker.check(force, channel())

        @app.get("/healthz")
        async def healthz():
            return {"ok": True, "version": __version__}

        @app.get('/avatar.png')
        async def avatar():
            from pathlib import Path
            data = (Path(__file__).resolve().parents[1] / 'assets/avatar.png').read_bytes()
            return Response(content=data, media_type='image/png')

        @app.get("/", response_class=HTMLResponse)
        async def index():
            return templates.CONSOLE_HTML.replace("__CSS__", templates.BASE_CSS).replace(
                "__VERSION__", __version__
            )

        @app.get("/wizard", response_class=HTMLResponse)
        async def wizard():
            return templates.WIZARD_HTML.replace("__CSS__", templates.BASE_CSS).replace(
                "__VERSION__", __version__
            )

        # ------------------------------ 状态与列表
        @app.get("/api/state")
        async def api_state():
            k = console.kernel
            snap = k.state.snapshot()
            current = snap.current
            recent = [
                {
                    "time": e.at.strftime("%H:%M:%S"),
                    "severity": e.severity,
                    "action": action_label(e.action, k.hostcfg.load().labels if k.hostcfg.load() else None),
                    "message": e.short(120),
                }
                for e in k.events.recent(10)
            ]
            return {
                "host": {"alive": snap.host_alive, "pids": snap.host_pids},
                "qq": k.qq.status.as_dict(),
                "task": {
                    "running": snap.runtime.phase == 'running',
                    "paused": snap.runtime.paused,
                    "stop_hotkey_enabled": k.store.config.ui.stop_hotkey_enabled,
                    "phase": snap.runtime.phase,
                    "has_detail": current is not None,
                    "label": snap.current_label,
                    "elapsed_minutes": round(snap.elapsed_seconds / 60, 1),
                    "limit_minutes": snap.limit_minutes,
                    "progress_catches": snap.progress_catches,
                    "last_message": current.last_message[:120] if current else "",
                    "started_at": current.started_at.strftime("%m-%d %H:%M") if current else "",
                },
                "today": {
                    "sessions": snap.today_sessions,
                    "minutes": round(snap.today_minutes, 1),
                    "events": k.events.today_events,
                    "success_rate": snap.today_success_rate,
                },
                "stats": k.stats.snapshot(),
                "health": {
                    "warning": snap.health_warning,
                    "sources": snap.source_health,
                },
                "recent_events": recent,
                "alerts": k.alerts.recent(),
            }

        @app.get("/api/events")
        async def api_events(keyword: str = "", action: str = "", severity: str = "", limit: int = 100):
            k = console.kernel
            limit = max(1, min(500, limit))
            events = k.events.filtered(keyword=keyword, action=action, severity=severity, limit=limit)
            host = k.hostcfg.load()
            return {
                "events": [
                    {
                        "time": e.at.strftime("%m-%d %H:%M:%S"),
                        "severity": e.severity,
                        "action": action_label(e.action, host.labels if host else None),
                        "message": e.message[:400],
                    }
                    for e in events
                ],
                "total": len(k.events.ring),
            }

        @app.get("/api/logs/tail")
        async def api_tail(lines: int = 80):
            k = console.kernel
            text = _tail_filtered(k.hub.path("debug", "maafw.log"), lines)
            if not text:
                text = _tail_filtered(k.hub.path("debug", "agent", "maafw.log"), lines)
            return {"lines": text}

        # ------------------------------ 报表
        @app.get("/api/report")
        async def api_report(days: int = 1):
            k = console.kernel
            days = 7 if days >= 7 else 1
            report = k.history.report(days)
            return {
                "days": days,
                "text": cards.report_card(report, "周报" if days == 7 else "日报"),
                "computed_at": report["computed_at"].strftime("%H:%M:%S"),
                "totals": report["totals"],
            }

        # ------------------------------ 钓鱼统计
        @app.get("/api/fishing")
        async def api_fishing(mode: str = "daily"):
            k = console.kernel
            if mode == "round":
                stats = k.state.round_stats()
                return {"mode": "round", "text": cards.round_text(stats), "active": stats.active}
            if mode == "total":
                snap = k.state.snapshot()
                return {"mode": "total", "text": cards.stats_card(snap.stats, snap), "active": snap.stats is not None}
            day = k.history.fishing_day()
            prev = k.history.fishing_day(day.day - __import__("datetime").timedelta(days=1))
            text = cards.daily_fishing_text(day, prev if prev.sessions else None)
            return {"mode": "daily", "text": text, "active": bool(day.sessions), "day": day.day.isoformat(),
                    "issue": day.issue}

        @app.get("/api/fishing.png")
        async def api_fishing_png(mode: str = "daily"):
            engine = console.kernel.engine
            if mode not in {'round','total','daily','yesterday','last'}:
                return Response(status_code=400)
            handler = {'round':engine._fishing_round, 'total':engine._stats, 'daily':engine._fishing_daily,
                       'last':engine._fishing_last, 'yesterday':engine._fishing_yesterday}[mode]
            reply = handler()
            if not reply.images:
                return Response(status_code=404)
            png = reply.images[0]
            return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})

        # ------------------------------ 截图
        @app.get("/api/shot")
        async def api_shot():
            k = console.kernel
            shot = await k.shots.capture(force=True)
            if shot.ok and shot.jpeg:
                return Response(
                    content=shot.jpeg,
                    media_type="image/png" if shot.jpeg.startswith(b'\x89PNG') else "image/jpeg",
                    headers={"X-Shot-Source": shot.source, "Cache-Control": "no-store"},
                )
            return JSONResponse({"ok": False, "caption": shot.caption or shot.reason})

        # ------------------------------ 测试台
        @app.post("/api/testbench")
        async def api_testbench(payload: dict):
            k = console.kernel
            text = str((payload or {}).get("text") or "")
            return await asyncio.to_thread(k.engine.preview, text)

        @app.get("/api/testbench/recent")
        async def api_testbench_recent():
            k = console.kernel
            return {"routes": [r.as_dict() for r in reversed(k.engine.last_routes[-30:])]}

        # ------------------------------ 设置
        @app.get("/api/settings")
        async def api_settings_get():
            k = console.kernel
            cfg = k.store.snapshot()
            pending = list(k.qq.status.pending_openids) if k.qq else []
            return {
                "report_time": cfg.ui.report_time,
                "quiet_enabled": cfg.alerts.quiet_enabled,
                "stop_hotkey_enabled": cfg.ui.stop_hotkey_enabled,
                "quiet_start": cfg.alerts.quiet_start,
                "quiet_end": cfg.alerts.quiet_end,
                "dedupe_minutes": cfg.alerts.dedupe_minutes,
                'radiant_use_host_screenshot': cfg.alerts.radiant_use_host_screenshot,
                'radiant_screenshot_wait_ms': cfg.alerts.radiant_screenshot_wait_ms,
                'radiant_screenshot_dir': cfg.alerts.radiant_screenshot_dir,
                "streak_threshold": cfg.alerts.streak_threshold,
                "silent_minutes": cfg.alerts.silent_minutes,
                "task_stopped": cfg.alerts.task_stopped,
                "host_exit": cfg.alerts.host_exit,
                "failure_streak": cfg.alerts.failure_streak,
                "silent_task": cfg.alerts.silent_task,
                "daily_report": cfg.alerts.daily_report,
                "notify_completion": cfg.alerts.notify_completion,
                "periodic_enabled": cfg.alerts.periodic_enabled,
                "periodic_minutes": cfg.alerts.periodic_minutes,
                "periodic_on_start": cfg.alerts.periodic_on_start,
                "status_screenshot": cfg.alerts.status_screenshot,
                "remote_stop_enabled": cfg.ui.remote_stop_enabled,
                "remote_stop_hotkey": cfg.ui.remote_stop_hotkey,
                "no_catch": cfg.alerts.no_catch,
                "remote_start_enabled": cfg.ui.remote_start_enabled,
                "remote_start_hotkey": cfg.ui.remote_start_hotkey,
                "screenshot_enabled": cfg.ui.screenshot_enabled,
                "screenshot_min_interval_sec": cfg.ui.screenshot_min_interval_sec,
                "screenshot_cache_sec": cfg.ui.screenshot_cache_sec,
                "tray_enabled": cfg.ui.tray_enabled,
                "tray_follow_host": cfg.ui.tray_follow_host,
                "autostart": cfg.ui.autostart,
                "log_retention_days": cfg.ui.log_retention_days,
                "whitelist": list(cfg.whitelist),
                "pending_openids": pending,
                "auto_pair": cfg.qq.auto_pair,
            }

        @app.get("/api/commands")
        async def api_commands():
            return {"commands": router_mod.command_docs()}

        @app.post("/api/settings")
        async def api_settings_post(payload: dict):
            k = console.kernel
            k.store.load()
            cfg = k.store.snapshot()  # 校验通过再发布，避免错误请求部分生效
            payload = payload or {}
            for key in ("report_time", "quiet_start", "quiet_end"):
                if key in payload and util.parse_hhmm(str(payload[key]), None) is None:
                    return JSONResponse({"ok": False, "error": "时间格式应为 HH:MM"}, status_code=400)
            from ..win32.hotkey import normalize_hotkey, HotkeyError
            for key, expected in [('radiant_use_host_screenshot', bool), ('radiant_screenshot_wait_ms', int), ('radiant_screenshot_dir', str)]:
                if key not in payload:
                    continue
                value = payload[key]
                if type(value) is not expected:
                    return JSONResponse({'ok': False, 'error': '焕彩截图参数类型错误'}, status_code=400)
                if expected is int:
                    value = min(10000, max(500, value))
                if expected is str and (len(value) > 512 or '\x00' in value):
                    return JSONResponse({'ok': False, 'error': '截图目录无效或过长'}, status_code=400)
                setattr(cfg.alerts, key, value)
            for key in ('remote_stop_enabled', 'no_catch'):
                if key in payload and type(payload[key]) is not bool:
                    return JSONResponse({'ok': False, 'error': '开关必须为布尔值'}, status_code=400)
            if 'remote_stop_hotkey' in payload:
                try:
                    cfg.ui.remote_stop_hotkey = normalize_hotkey(payload['remote_stop_hotkey'])
                except (HotkeyError, TypeError, AttributeError) as exc:
                    return JSONResponse({'ok': False, 'error': str(exc)}, status_code=400)
            for key in ('remote_start_enabled',):
                if key in payload and type(payload[key]) is not bool:
                    return JSONResponse({'ok': False, 'error': '启动开关必须为布尔值'}, status_code=400)
            if 'remote_start_hotkey' in payload:
                try:
                    cfg.ui.remote_start_hotkey = normalize_hotkey(payload['remote_start_hotkey'])
                except HotkeyError as exc:
                    return JSONResponse({'ok': False, 'error': str(exc)}, status_code=400)
            mapping = {
                "quiet_enabled": ("alerts", bool),
                "stop_hotkey_enabled": ("ui", bool),
                "remote_stop_enabled": ("ui", bool),
                "no_catch": ("alerts", bool),
                "remote_start_enabled": ("ui", bool),
                "report_time": ("ui", str),
                "quiet_start": ("alerts", str),
                "quiet_end": ("alerts", str),
                "dedupe_minutes": ("alerts", int),
                "streak_threshold": ("alerts", int),
                "silent_minutes": ("alerts", int),
                "task_stopped": ("alerts", bool),
                "host_exit": ("alerts", bool),
                "failure_streak": ("alerts", bool),
                "silent_task": ("alerts", bool),
                "daily_report": ("alerts", bool),
                "notify_completion": ("alerts", bool),
                "periodic_enabled": ("alerts", bool),
                "periodic_minutes": ("alerts", int),
                "periodic_on_start": ("alerts", bool),
                "status_screenshot": ("alerts", bool),
                "screenshot_enabled": ("ui", bool),
                "screenshot_min_interval_sec": ("ui", int),
                "screenshot_cache_sec": ("ui", int),
                "tray_enabled": ("ui", bool),
                "tray_follow_host": ("ui", bool),
                "autostart": ("ui", bool),
                "log_retention_days": ("ui", int),
            }
            unknown = set(payload) - set(mapping) - {'remote_start_hotkey', 'remote_stop_hotkey', 'radiant_use_host_screenshot', 'radiant_screenshot_wait_ms', 'radiant_screenshot_dir'}
            if unknown:
                return JSONResponse({'ok': False, 'error': '未知设置项：' + ', '.join(sorted(unknown))}, status_code=400)
            autostart_changed = False
            for key, (section, caster) in mapping.items():
                if key not in payload:
                    continue
                value = payload[key]
                if caster is bool and type(value) is not bool:
                    return JSONResponse({'ok': False, 'error': f'{key} 必须为布尔值'}, status_code=400)
                if caster is int and (type(value) is not int):
                    return JSONResponse({'ok': False, 'error': f'{key} 必须为整数'}, status_code=400)
                if caster is str and not isinstance(value, str):
                    return JSONResponse({'ok': False, 'error': f'{key} 必须为文本'}, status_code=400)
                try:
                    value = caster(value)
                except (TypeError, ValueError):
                    return JSONResponse({'ok': False, 'error': f'{key} 格式无效'}, status_code=400)
                section_obj = getattr(cfg, section)
                if key == "screenshot_min_interval_sec":
                    value = max(8, min(120, value))
                if key in ("dedupe_minutes", "streak_threshold", "silent_minutes", "log_retention_days"):
                    value = max(1, value)
                if key == "periodic_minutes":
                    value = max(1, min(1440, value))
                setattr(section_obj, key, value)
                if key == "autostart":
                    autostart_changed = value != k.store.config.ui.autostart
            if autostart_changed and not _sync_autostart(cfg.ui.autostart):
                return JSONResponse({'ok': False, 'error': '写入开机自启失败，设置未保存'}, status_code=500)
            k.store.save(cfg)
            return {"ok": True}

        # ------------------------------ 白名单
        @app.post("/api/whitelist")
        async def api_whitelist_add(payload: dict):
            k = console.kernel
            entry = str((payload or {}).get("entry") or "").strip()
            if not entry:
                return JSONResponse({"ok": False, "error": "空条目"}, status_code=400)
            cfg = k.store.load()
            added = cfg.add_whitelist(entry)
            k.store.save(cfg)
            if entry.lower().startswith("openid:") and k.qq:
                k.qq._clear_pending(entry[7:].strip())
            return {"ok": True, "added": added}

        @app.delete("/api/whitelist")
        async def api_whitelist_remove(entry: str):
            k = console.kernel
            cfg = k.store.load()
            removed = cfg.remove_whitelist(entry)
            k.store.save(cfg)
            return {"ok": True, "removed": removed}

        # ------------------------------ 诊断
        @app.get("/api/diag")
        async def api_diag():
            k = console.kernel
            sources = [h.as_dict() for h in k.hub.health()]
            ok, detail = settings.validate_host_path(k.cfg.host_path) if k.cfg.host_path else (False, "未配置路径")
            return {
                "sources": sources,
                "daily": k.alerts.daily_status(),
                "harvest": k.stats.ledger.harvest_status(),
                "host_path": k.cfg.host_path,
                "host_path_ok": ok,
                "host_path_detail": detail,
                "qq": k.qq.status.as_dict() if k.qq else {},
                "version": __version__,
                "python": sys.version.split()[0],
            }

        @app.post("/api/alerts/test")
        async def api_alert_test():
            k = console.kernel
            ok = await k.alerts.send_test()
            return {"ok": bool(ok), "detail": "QQ 已接受推送" if ok else "未确认送达，请检查白名单、连接和发送日志"}

        # ------------------------------ 初始化向导
        @app.get("/api/detect-host")
        async def api_detect_host():
            detected = settings.detect_host_path()
            if detected:
                return {"host_path": detected, "detail": f"已找到：{detected}"}
            return {"host_path": "", "detail": "未自动找到，请手动填写 MaaPetit.exe 所在目录"}

        @app.get("/api/setup-state")
        async def api_setup_state():
            k = console.kernel
            cfg = k.store.snapshot()
            return {
                "host_path": cfg.host_path,
                "appid": cfg.qq.appid,
                "secret_mask": settings.mask_secret(cfg.qq.secret),
                "setup_done": cfg.setup_done,
            }

        @app.post("/api/setup")
        async def api_setup(payload: dict):
            k = console.kernel
            payload = payload or {}
            host_path = settings.normalize_host_path(str(payload.get("host_path") or ""))
            checks: list[dict[str, object]] = []
            if host_path:
                ok, detail = settings.validate_host_path(host_path)
                checks.append({"label": "MaaPetit 路径", "ok": ok, "detail": detail})
                if not ok:
                    return {"ok": False, "detail": "路径校验失败，请检查后重试", "checks": checks}
            cfg = k.store.snapshot()
            if host_path:
                cfg.host_path = host_path
            appid = str(payload.get("appid") or "").strip()
            secret = str(payload.get("secret") or "").strip()
            token = str(payload.get("token") or "").strip()
            if appid:
                cfg.qq.appid = appid
            if secret:
                cfg.qq.set_secret(secret)
            if token:
                cfg.qq.token = token
            checks.append(
                {
                    "label": "QQ 凭据",
                    "ok": bool(cfg.qq.appid and cfg.qq.secret),
                    "detail": "已加密保存" if cfg.qq.secret else "未填写 AppSecret（机器人将不连接）",
                }
            )
            for entry in payload.get("whitelist") or []:
                cfg.add_whitelist(str(entry))
            cfg.setup_done = True
            k.store.save(cfg)
            result = await k.rebuild()
            health = [h.as_dict() for h in k.hub.health()]
            for item in health:
                checks.append({"label": item["label"], "ok": item["ok"], "detail": item["detail"]})
            return {
                "ok": True,
                "detail": "已保存。若刚填入 QQ 凭据，连接会在宿主运行后生效。",
                "checks": checks,
                "sources": result.get("sources", []),
            }

        return app


def _tail_filtered(path: Path, lines: int = 80, max_bytes: int = 2 * 1024 * 1024) -> list[str]:
    """只读尾部 2MB 并做关键字索引（PRD R-03：禁止全文加载）。"""
    try:
        size = path.stat().st_size
    except OSError:
        return []
    start = max(0, size - max_bytes)
    try:
        with path.open("rb") as fh:
            fh.seek(start)
            data = fh.read()
    except OSError:
        return []
    text = data.decode("utf-8", "replace")
    all_lines = text.splitlines()
    keywords = ("error", "failed", "exception", "fail", "warn", "错误", "失败", "异常")
    hits = [line for line in all_lines if any(k in line.lower() for k in keywords)]
    selected = hits[-lines:] if hits else all_lines[-lines:]
    return selected


def _sync_autostart(enabled: bool) -> bool:
    from ..daemon.autostart import set_autostart
    return set_autostart(enabled)
