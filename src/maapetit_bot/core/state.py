"""实时状态汇总：把各数据源合成一份供指令、告警、Web 仪表盘复用的快照。"""

from __future__ import annotations

import copy
import logging
import re
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from .. import util
from ..sources import EventStream, FishingStats, HistoryIndex, HostConfigSource, PerfSource, SourceHub, StatsSource
from ..sources.events import Event, SessionState, action_label, task_category
from ..win32 import processes
from ..sources.runtime import Runtime, read_runtime
from .host_status import HostEvidence, HostStatus, determine_host_status

STALE_SESSION_MINUTES = 20


@dataclass
class TaskStatus:
    task_name: str
    label: str
    enabled: bool
    instance_name: str
    state: str  # running | done | failed | idle
    detail: str = ""


@dataclass
class RoundStats:
    """钓鱼使用宿主当前会话，做菜看已完成轮数，其它看时长。"""


    active: bool
    category: str = "fishing"  # fishing | cooking | assist | system | other
    finished: bool = False     # True = 最近一轮已结束的快照
    label: str = ""
    started_at: datetime | None = None
    elapsed_seconds: float = 0.0
    catches: int = 0
    casts: int = 0
    gold: int = 0
    purple: int = 0
    radiant: int = 0
    radiant_fish: dict[str, int] = field(default_factory=dict)
    cooking_rounds: int = 0
    note: str = ""
    status: str = ""
    profit: object | None = None
    issue: str = ""
    fish_meta: dict[str, dict] = field(default_factory=dict)
    fish: list[tuple[str, int]] = field(default_factory=list)

    @property
    def hit_rate(self) -> float | None:
        return self.catches / self.casts * 100 if self.casts else None

    @property
    def per_hour(self) -> float:
        hours = self.elapsed_seconds / 3600.0
        return self.catches / hours if hours > 0.01 else 0.0


@dataclass(frozen=True)
class Snapshot:
    at: datetime
    host_alive: bool
    host_pids: list[int]
    current: SessionState | None
    current_label: str
    elapsed_seconds: float
    limit_minutes: int | None
    progress_catches: int | None
    progress_casts: int | None
    stats: FishingStats | None
    session_events: list[Event]
    tasks: list[TaskStatus]
    today_sessions: int
    today_minutes: float
    today_success_rate: float | None
    health_warning: str
    runtime: Runtime = field(default_factory=Runtime)
    host_status: HostStatus = field(init=False)
    host_born: float = 0
    qq_connected: bool = False
    source_health: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self):
        started = self.current.started_at.timestamp() if self.current else 0
        evidence = HostEvidence(len(self.host_pids), self.runtime, session_start=started, born=self.host_born)
        status = determine_host_status(evidence)
        object.__setattr__(self, 'host_status', status)
        if status.phase != 'running':
            object.__setattr__(self, 'tasks', [
                replace(task, state=status.phase, detail='') if task.state == 'running' else task
                for task in self.tasks
            ])

    @property
    def identity(self):
        return (tuple(self.host_pids), self.host_born, self.runtime.start, self.runtime.ids)


class LiveState:
    """共享状态容器。线程安全：数据源读取有锁，快照 1 秒内复用。"""

    def __init__(
        self,
        hub: SourceHub,
        events: EventStream,
        perf: PerfSource,
        stats: StatsSource,
        hostcfg: HostConfigSource,
        history: HistoryIndex,
    ) -> None:
        self.hub = hub
        self.events = events
        self.perf = perf
        self.stats_src = stats
        self.hostcfg = hostcfg
        self.history = history
        self.qq_connected = False
        self._lock = threading.RLock()
        self._cache: tuple[float, Snapshot] | None = None
        self._runtime_paused: bool | None = None
        self._runtime_session: tuple | None = None
        self._last_difference = None

    def round_stats(self, max_age: float = 1.0) -> RoundStats:
        snap = self.snapshot(max_age)
        phase = snap.host_status.phase
        if not snap.current or phase != 'running':
            if phase not in ('offline', 'idle'):
                return RoundStats(active=False, issue={'running': '宿主任务运行中，等待本轮明细',
                    'paused': '宿主任务已暂停', 'stopping': '宿主任务正在停止',
                    'preparing': '宿主正在准备任务'}.get(phase, '暂时无法确认任务状态'))
            return RoundStats(active=False)
        current = snap.current
        candidates = []
        if current.action in ("MaaPetit_Fishing", 'MaaPetit_FishingBazaarBridge', 'MaaPetit_BazaarFishing'):
            raw = self.history.ledger.doc() if self.history.ledger else None
            if raw is None:
                return RoundStats(active=True, label=snap.current_label, started_at=current.started_at,
                                  elapsed_seconds=snap.elapsed_seconds, note=current.last_message,
                                  issue='账本暂不可用')
            candidates = [s for s in self.history.ledger.running_rounds(raw)
                          if s.started_at and current.started_at and
                          abs(s.started_at.timestamp() - current.started_at.timestamp()) <= 300]
            if len(candidates) != 1 or candidates[0].mode not in {'coastal','spot','bazaar_bridge','inland_lake'}:
                return RoundStats(active=True, label=snap.current_label, started_at=current.started_at,
                                  elapsed_seconds=snap.elapsed_seconds, note=current.last_message,
                                  issue='通用钓鱼无法确认唯一模式' if candidates else '账本尚无匹配的运行中会话')
        category = task_category(current.action)
        if category == "fishing":
            # 账本优先：宿主已按会话记录 casts/catches/品质/焕彩，不再用总量相减
            ledger = getattr(self.history, "ledger", None)
            session = candidates[0] if candidates else (ledger.current_session() if ledger else None)
            if session is not None and self._session_belongs_to(session, current) and self._matches_run(session, getattr(snap, 'runtime', Runtime())):
                if not session.issue:
                    return self._round_from_ledger(session, snap.current_label, current, ledger)
                issue = session.issue
                if current.action in ("MaaPetit_Fishing", 'MaaPetit_FishingBazaarBridge', 'MaaPetit_BazaarFishing'):
                    issue += "；通用钓鱼无法确认唯一模式"
            else:
                issue = "账本暂不可用" if not snap.stats else "账本尚无匹配的运行中会话"
        else:
            issue = ""
        return RoundStats(
            active=True, category=category, label=snap.current_label,
            started_at=current.started_at, elapsed_seconds=snap.elapsed_seconds,
            cooking_rounds=current.cooking_rounds if category == "cooking" else 0,
            note=current.last_message, issue=issue,
        )

    @staticmethod
    def _matches_run(session, runtime) -> bool:
        task_id = session.meta.get('maa_task_id')
        if task_id and runtime.ids and str(task_id) not in map(str, runtime.ids):
            return False
        if not runtime.entries:
            return True  # 兼容旧版运行记录
        aliases = {'MaaPetit_BazaarFishing', 'MaaPetit_FishingBazaarBridge'}
        return any(entry in (session.action, 'MaaPetit_Fishing') or
                   (session.mode == 'bazaar_bridge' and entry in aliases) for entry in runtime.entries)

    @staticmethod
    def _session_belongs_to(session, current) -> bool:
        """账本会话是否就是当前这一轮（避免把上一轮当成正在跑）。"""
        if not session.running or task_category(current.action) != "fishing":
            return False
        aliases = {"MaaPetit_FishingBazaarBridge": "MaaPetit_BazaarBridgeFishing",
                   "MaaPetit_BazaarFishing": "MaaPetit_BazaarBridgeFishing"}
        if current.action != "MaaPetit_Fishing" and aliases.get(current.action, current.action) != session.action:
            return False
        if not session.started_at or not current.started_at:
            return False
        return abs(session.started_at.timestamp() - current.started_at.timestamp()) <= 300

    def _round_from_ledger(self, session, label: str, current, ledger) -> RoundStats:
        fish = sorted(session.fish, key=lambda item: -item.count)
        elapsed = float(session.duration_secs or 0)
        if session.running and current.started_at:
            live = (util.now_local() - current.started_at).total_seconds()
            elapsed = max(elapsed, live)
        profit = ledger.estimate(fish, max(elapsed / 60.0, 0.1)) if ledger is not None else None
        return RoundStats(
            active=True,
            category="fishing",
            label=label,
            started_at=session.started_at or current.started_at,
            elapsed_seconds=elapsed,
            catches=session.catches,
            casts=session.casts,
            gold=session.gold,
            purple=session.purple,
            radiant=session.radiant,
            radiant_fish=dict(session.radiant_fish),
            status=session.status,
            note=session.stop_reason or current.last_message,
            profit=profit,
            fish=[(item.name, item.count) for item in fish],
            fish_meta={item.name: {"rarity": item.rarity} for item in fish},
        )

    def snapshot(self, max_age: float = 1.0) -> Snapshot:
        now = util.now_local()
        with self._lock:
            if self._cache and (now.timestamp() - self._cache[0]) < max_age:
                return self._cache[1]
            stats = self.stats_src.load()
            host = self.hostcfg.load()
            host_procs = processes.host_processes()
            host_alive = bool(host_procs)
            current = self.events.current
            runtime = read_runtime(self.hub, host_procs[0], now) if len(host_procs) == 1 else Runtime()
            if current and task_category(current.action) == 'assist':
                if not runtime.entries and runtime.phase == 'running' and current.started_at.timestamp() >= runtime.start - 2:
                    runtime = Runtime()  # 辅助事件不能替代正式任务入口或授权启动
                current = None
            born = (getattr(host_procs[0], 'started_at', None) or 0) if len(host_procs) == 1 else 0
            if runtime.assist_only:
                current = None
            if current and (current.started_at.timestamp() < born or
                            (runtime.start and current.started_at.timestamp() < runtime.start - 2)):
                current = None
            if current is None and runtime.phase == 'running' and runtime.ids and not runtime.entries:
                # 只有提交编号，没有任务入口或启动事件，无法区分辅助与正式任务。
                runtime = Runtime()
            # D1 events are process-local and may not contain the task that was
            # already running when the bot restarted. Recover only from one
            # matching running ledger session and a confirmed live host run.
            ledger = getattr(self.history, "ledger", None)
            if (current is None and len(host_procs) == 1 and runtime.phase == 'running'
                    and not runtime.assist_only and ledger is not None):
                doc = ledger.doc()
                running = ledger.running_rounds(doc) if doc is not None else []
                eligible = [s for s in running if s.started_at and
                            self._matches_run(s, runtime) and
                            max(born, runtime.start - 2) <= s.started_at.timestamp() <= now.timestamp() + 1 and
                            (not runtime.start or s.started_at.timestamp() <= runtime.start + 300)]
                if len(eligible) == 1:
                    session = eligible[0]
                    current = SessionState(pid=0, action=session.action, started_at=session.started_at,
                                           last_event_at=now, last_message='从宿主运行态与账本恢复当前任务')
            if (current is None and runtime.phase == 'running' and not runtime.assist_only
                    and len(runtime.entries) == 1 and task_category(runtime.entries[0]) == 'fishing'
                    and runtime.entries[0] != 'MaaPetit_Fishing'):
                current = SessionState(action=runtime.entries[0],
                    started_at=datetime.fromtimestamp(runtime.start, now.tzinfo), last_event_at=now)
            if current and (len(host_procs) != 1 or runtime.phase == 'preparing'
                            or (runtime.phase == 'idle' and current.started_at.timestamp() <= runtime.finish)
                            or (runtime.phase == 'unknown' and now - current.last_event_at > timedelta(minutes=STALE_SESSION_MINUTES))):
                current = None
            perf_today = self.perf.summary(1, now)
            tasks = self._task_status(host, current)
            label = action_label(current.action, host.labels if host else None) if current else ""
            progress_catches = progress_casts = None
            if current:
                ledger = getattr(self.history, "ledger", None)
                session = ledger.current_session() if ledger is not None else None
                if (session and not session.issue and self._session_belongs_to(session, current)
                        and self._matches_run(session, runtime)):
                    progress_catches = session.catches
                    progress_casts = session.casts
            limit = None
            snap = Snapshot(
                at=now,
                host_alive=host_alive,
                host_pids=[p.pid for p in host_procs],
                runtime=runtime,
                host_born=born,
                current=copy.copy(current),
                current_label=label,
                elapsed_seconds=(now - current.started_at).total_seconds() if current else 0.0,
                limit_minutes=limit,
                progress_catches=progress_catches,
                progress_casts=progress_casts,
                stats=stats,
                session_events=[e for e in self.events.recent(3) if task_category(e.action) != 'assist'],
                tasks=tasks,
                today_sessions=int(perf_today.get("sessions") or 0),
                today_minutes=float(perf_today.get("minutes") or 0.0),
                today_success_rate=perf_today.get("success_rate"),  # type: ignore[arg-type]
                health_warning=self.hub.health_warning_line(),
                qq_connected=self.qq_connected,
                source_health=[h.as_dict() for h in self.hub.health()],
            )
            self._cache = (now.timestamp(), snap)
            return snap

    def _task_status(self, host, current: SessionState | None) -> list[TaskStatus]:
        out: list[TaskStatus] = []
        if not host:
            return out
        recent_sessions = {r.action: r for r in self.events.sessions[-12:]}
        known_actions = list(recent_sessions) + ([current.action] if current else [])
        known_actions += [e.action for e in self.events.recent(50)]
        for task in host.tasks:
            state = "idle"
            detail = ""
            action = _action_for_task(task.task_name, known_actions)
            if current and action and current.action == action:
                state = "running"
                detail = f"已运行 {util.fmt_duration(current.last_event_at - current.started_at)}"
            elif action and action in recent_sessions:
                record = recent_sessions[action]
                if record.abnormal:
                    state = "failed"
                    detail = record.reason or "已停止"
                else:
                    state = "done"
                    detail = f"{record.ended_at.strftime('%H:%M')} 结束"
            if not task.enabled and state == "idle":
                detail = detail or "未启用"
            out.append(
                TaskStatus(
                    task_name=task.task_name,
                    label=task.label,
                    enabled=task.enabled,
                    instance_name=task.instance_name,
                    state=state,
                    detail=detail,
                )
            )
        return out

    def _limit_minutes(self, current: SessionState | None, host) -> int | None:
        """仅汇报实际运行时长；自定义停止上限不作为运行时间展示。"""
        return None

    def observe(self, snap: Snapshot) -> list[tuple]:
        """仅由轮询者提交采样；查询不改变事件流，也不生成通知。"""
        with self._lock:
            phase = snap.host_status.phase
            legacy = snap.runtime.phase if snap.host_alive else 'offline'
            difference = (legacy, phase, snap.host_status.reason) if legacy != phase else None
            if difference and difference != self._last_difference:
                logging.getLogger('bot').info('宿主状态对照 %s -> %s：%s', *difference)
            self._last_difference = difference
            if phase in ('running', 'paused') and snap.current and not snap.current.pid and self.events.current is None:
                self.events.current = copy.copy(snap.current)
            if phase == 'unknown':
                return []
            previous = self._runtime_paused if self._runtime_session == snap.identity else None
            self._runtime_session = snap.identity
            self._runtime_paused = phase == 'paused' if phase in ('running', 'paused') else None
            if previous is None or self._runtime_paused is None or previous == self._runtime_paused:
                return []
            return [('paused' if self._runtime_paused else 'resumed', snap.at.timestamp(), snap.identity)]

    def invalidate(self) -> None:
        with self._lock:
            self._cache = None

    # -- 供告警与报表使用
    def recent_abnormal(self, minutes: int = 60) -> list[Event]:
        start = util.now_local() - timedelta(minutes=minutes)
        return [e for e in self.events.ring if e.severity == "critical" and e.at >= start]


def _tokens(text: str) -> frozenset[str]:
    cleaned = text.replace("MaaPetit_", "").replace("_", " ")
    cleaned = re.sub(r"(?<!^)(?=[A-Z])", " ", cleaned)
    return frozenset(t.lower() for t in cleaned.split() if t)


def _action_for_task(task_name: str, known_actions: list[str]) -> str | None:
    """``fishing_coastal`` ↔ ``MaaPetit_CoastalFishing``：按词集合匹配。

    宿主动作名与 taskName 的词序不同（CoastalFishing vs fishing_coastal），
    因此比较词集合而不是拼字符串。
    """
    if not task_name:
        return None
    wanted = _tokens(task_name)
    for action in known_actions:
        if _tokens(action) == wanted:
            return action
    # 词序/词数不完全一致时（fishing_bazaar_bridge ↔ FishingBazaarBridge）按相似度兜底
    best: tuple[float, str] | None = None
    for action in known_actions:
        got = _tokens(action)
        if not got or not wanted:
            continue
        score = len(got & wanted) / len(got | wanted)
        if score >= 0.6 and (best is None or score > best[0]):
            best = (score, action)
    return best[1] if best else None


TASK_STATE_LABELS = {
    "running": "运行中",
    "paused": "已暂停",
    "stopping": "正在停止",
    "unknown": "状态待确认",
    "done": "已完成",
    "failed": "失败",
    "idle": "未启动",
}
