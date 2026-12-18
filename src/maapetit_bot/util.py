"""通用小工具：时间、时长文案、安全文本截断。"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

# 统计日分界：早上 6 点。凌晨 0:00–5:59 的渔获算前一天（与玩家的作息直觉一致）
DAY_CUTOFF_HOUR = 6


def now_local() -> datetime:
    return datetime.now().astimezone()


def stat_day(at: datetime | None = None) -> date:
    """返回某时刻所属的统计日（以早上 6 点为界）。"""
    moment = at or now_local()
    return (moment - timedelta(hours=DAY_CUTOFF_HOUR)).date()


def stat_day_start(day: date) -> datetime:
    """统计日的起点：当天早上 6 点。"""
    return datetime.combine(day, time(hour=DAY_CUTOFF_HOUR)).astimezone()


def stat_day_label(day: date) -> str:
    return f"{day:%m-%d}（06:00 起）"


def fmt_duration(delta: timedelta | float) -> str:
    """把时长写成「3 小时 12 分」/「52 分钟」。"""
    seconds = delta.total_seconds() if isinstance(delta, timedelta) else float(delta)
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    if hours and minutes:
        return f"{hours} 小时 {minutes} 分"
    if hours:
        return f"{hours} 小时"
    if minutes:
        return f"{minutes} 分钟"
    return f"{seconds} 秒"


def fmt_clock(at: datetime | None) -> str:
    return at.strftime("%H:%M") if at else "—"


def fmt_day(at: datetime | None) -> str:
    return at.strftime("%m-%d") if at else "—"


def parse_hhmm(text: str, default: time) -> time:
    try:
        hour, minute = text.strip().split(":")
        return time(int(hour), int(minute))
    except Exception:
        return default


def in_range(now: datetime, start: time, end: time) -> bool:
    """支持跨零点区间，如 01:00–07:00。"""
    current = now.time()
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def clamp_text(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def next_run(now: datetime, at: time) -> datetime:
    candidate = datetime.combine(now.date(), at).astimezone()
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate
