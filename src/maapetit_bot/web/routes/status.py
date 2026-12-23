import sys

from ... import __version__, settings
from ...sources.events import action_label


def register(app, console):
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
                "running": snap.host_status.phase == 'running',
                "paused": snap.host_status.phase == 'paused',
                "reason": snap.host_status.reason,
                "stop_hotkey_enabled": k.store.config.ui.stop_hotkey_enabled,
                "phase": snap.host_status.phase,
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
