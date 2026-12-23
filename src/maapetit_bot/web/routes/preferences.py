from fastapi.responses import JSONResponse

from ... import util
from ...core import router as router_mod


def register(app, console):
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
            "silent_minutes": cfg.alerts.silent_minutes,
            "task_stopped": cfg.alerts.task_stopped,
            "host_exit": cfg.alerts.host_exit,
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
        from ...win32.hotkey import normalize_hotkey, HotkeyError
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
            "silent_minutes": ("alerts", int),
            "task_stopped": ("alerts", bool),
            "host_exit": ("alerts", bool),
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
            if key in ("dedupe_minutes", "silent_minutes", "log_retention_days"):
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


def _sync_autostart(enabled: bool) -> bool:
    from ...daemon.autostart import set_autostart
    return set_autostart(enabled)
