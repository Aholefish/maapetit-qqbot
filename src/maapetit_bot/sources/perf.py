"""D2 数据源：``logs/performance/*.json``（每次任务的耗时与结果）。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .base import SourceHub

from .. import util

_NAME_TIME = re.compile(r"^(\d{8})-(\d{6})")


@dataclass
class PerfRecord:
    action: str
    succeeded: bool
    elapsed_ms: float
    agent_cpu_ms: float
    ended_at: datetime
    source: str
    counters: dict[str, float]

    @property
    def minutes(self) -> float:
        return self.elapsed_ms / 60000.0


class PerfSource:
    """增量解析性能记录；文件名内嵌结束时间，无需读内容时间字段。"""

    def __init__(self, hub: SourceHub) -> None:
        self.hub = hub
        self._cache: dict[str, tuple[float, PerfRecord | None]] = {}

    @property
    def perf_dir(self) -> Path:
        return self.hub.path("logs", "performance")

    def records(self) -> list[PerfRecord]:
        items: list[PerfRecord] = []
        try:
            files = list(self.perf_dir.glob("*.json"))
        except OSError:
            self.hub.set_health("perf", "任务性能 (D2)", False, "目录不可读", str(self.perf_dir))
            return []
        if not files:
            # 宿主会在跨日/启动时清理 performance 目录，空目录不等于数据源异常
            self.hub.set_health(
                "perf", "任务性能 (D2)", True, "暂无记录（宿主未产生或已清理）", str(self.perf_dir)
            )
            return []
        bad = 0
        fresh = 0
        now_ts = __import__("time").time()
        for path in files:
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            cached = self._cache.get(path.name)
            if cached and cached[0] == mtime:
                if cached[1]:
                    items.append(cached[1])
                continue
            record = self._parse(path)
            self._cache[path.name] = (mtime, record)
            if record is None:
                bad += 1
                # 刚写入的文件可能还是半截，不算格式异常
                if now_ts - mtime < 300:
                    fresh += 1
                continue
            items.append(record)
        items.sort(key=lambda r: r.ended_at)
        if bad and bad == len(files) and fresh < bad:
            self.hub.set_health("perf", "任务性能 (D2)", False, "所有记录解析失败（格式可能已变）", str(self.perf_dir))
        elif bad and bad == len(files):
            self.hub.set_health("perf", "任务性能 (D2)", True, "记录正在写入", str(self.perf_dir))
        else:
            detail = f"{len(files)} 条记录" + (f"，{bad} 条解析失败" if bad else "")
            self.hub.set_health("perf", "任务性能 (D2)", True, detail, str(self.perf_dir))
        return items

    def _parse(self, path: Path) -> PerfRecord | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(raw, dict) or "action" not in raw:
            return None
        ended = _time_from_name(path.name)
        if ended is None:
            return None
        counters = raw.get("counters") or {}
        return PerfRecord(
            action=str(raw.get("action") or ""),
            succeeded=bool(raw.get("succeeded", False)),
            elapsed_ms=float(raw.get("elapsed_ms") or 0),
            agent_cpu_ms=float(raw.get("agent_cpu_ms") or 0),
            ended_at=ended,
            source=path.name,
            counters={k: float(v) for k, v in counters.items() if isinstance(v, (int, float))},
        )

    # -- 统计
    def summary(self, days: int = 1, now: datetime | None = None) -> dict[str, object]:
        now = now or datetime.now().astimezone()
        start_day = util.stat_day(now) - __import__("datetime").timedelta(days=days - 1)
        start = util.stat_day_start(start_day)
        records = [r for r in self.records() if r.ended_at >= start]
        total = len(records)
        ok = sum(1 for r in records if r.succeeded)
        return {
            "sessions": total,
            "succeeded": ok,
            "failed": total - ok,
            "success_rate": round(ok / total * 100, 1) if total else None,
            "minutes": round(sum(r.minutes for r in records), 1),
            "agent_cpu_ms": round(sum(r.agent_cpu_ms for r in records)),
            "last": records[-1] if records else None,
            "records": records,
        }

    def failure_streak(self, action: str) -> int:
        """同一任务最近连续失败次数（按结束时间倒序）。"""
        streak = 0
        for record in reversed(self.records()):
            if record.action != action:
                continue
            if record.succeeded:
                break
            streak += 1
        return streak

    def last_record(self, action: str) -> "PerfRecord | None":
        for record in reversed(self.records()):
            if record.action == action:
                return record
        return None

    def by_day(self, days: int = 8, now: datetime | None = None) -> dict[date, list[PerfRecord]]:
        now = now or datetime.now().astimezone()
        start = now - __import__("datetime").timedelta(days=days)
        buckets: dict[date, list[PerfRecord]] = {}
        for record in self.records():
            if record.ended_at < start:
                continue
            buckets.setdefault(util.stat_day(record.ended_at), []).append(record)
        return buckets

    def action_durations(self, days: int = 1) -> dict[str, float]:
        now = datetime.now().astimezone()
        data: dict[str, float] = {}
        for record in self.records():
            if record.ended_at < now - __import__("datetime").timedelta(days=days):
                continue
            data[record.action] = data.get(record.action, 0.0) + record.minutes
        return dict(sorted(data.items(), key=lambda kv: kv[1], reverse=True))


def _time_from_name(name: str) -> datetime | None:
    match = _NAME_TIME.match(name)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M%S").astimezone()
    except ValueError:
        return None
