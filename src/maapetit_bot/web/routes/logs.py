from pathlib import Path

from ...sources.events import action_label


def register(app, console):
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
