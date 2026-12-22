"""告警引擎：异常停止、连续失败、宿主退出、静默、日报（PRD FR-4）。

去重（10 分钟同类一次）与免打扰（显式开启后按时段抑制普通通知）都在这里。
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from .. import util
from ..render import cards, fishing_card
from ..sources import EventStream, HistoryIndex, PerfSource
from ..sources.events import Event, action_label, parse_radiant_catch
from .state import LiveState
from dataclasses import replace

Sender = Callable[[str, list[bytes] | None], Awaitable[bool | None]]


NO_CATCH_SECONDS = 300
NO_CATCH_TASKS = {
    'MaaPetit_CoastalFishing': ('fishing_coastal', '海岸钓鱼'),
    'MaaPetit_InlandLakeFishing': ('fishing_inland_lake', '鱼塘钓鱼'),
    'MaaPetit_BazaarBridgeFishing': ('fishing_bazaar_bridge', '星空街市绕桥钓鱼'),
}


@dataclass
class NoCatchTimer:
    session: tuple
    catches: int
    last: float | None
    elapsed: float = 0.0
    notified: bool = False


def _session_key(action: str, started_at: datetime | None) -> str:
    return f"{action}:{started_at.isoformat() if started_at else ''}"


def _quiet(cfg, now: datetime) -> bool:
    return cfg.alerts.quiet_enabled is True and util.in_range(now, util.parse_hhmm(cfg.alerts.quiet_start, now.time()),
                         util.parse_hhmm(cfg.alerts.quiet_end, now.time()))


@dataclass
class AlertRecord:
    at: datetime
    kind: str
    text: str
    sent: bool = False
    status: str = "已排队"
    detail: str = ""
    intent: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "at": self.at.strftime("%Y-%m-%d %H:%M:%S"),
            "kind": self.kind,
            "text": self.text,
            "sent": self.sent,
            "status": self.status,
            "detail": self.detail,
            "session": self.intent,
        }


class AlertEngine:
    def __init__(
        self,
        state: LiveState,
        events: EventStream,
        perf: PerfSource,
        history: HistoryIndex,
        config_provider: Callable[[], object],
        send: Sender | None = None,
        shots=None,
        config_store=None,
        daily_sender: Callable[..., Awaitable[bool]] | None = None,
        round_reply: Callable | None = None,
        radiant_sender: Callable | None = None,
    ) -> None:
        self.state = state
        self.events = events
        self.perf = perf
        self.history = history
        self.config = config_provider
        self.send = send
        from ..sources.radiant_shots import RadiantScreenshotLocator
        self.radiant_locator = RadiantScreenshotLocator()
        self._radiant_lock = asyncio.Lock()
        self.shots = shots
        self.config_store = config_store
        self._dedupe: dict[str, float] = {}
        self._host_alive_prev: bool | None = None
        self._host_pid_prev = None
        self._watch_since = time.time()
        self._monitor_started = self._watch_since
        self._observed_task = ''
        self._last_completion = None
        self._failure_cursor = self._watch_since
        self._failure_attempts = {}
        self._host_exit_at: datetime | None = None
        self._last_daily = self.config().daily_report_sent_on
        self._retry_day = ""
        self._retry_at = 0.0
        self._retry_delay = 30
        self._daily_parts: set[tuple[str, str, int]] = set()
        self._daily_account = ''
        self.daily_sender = daily_sender
        self.round_reply = round_reply
        self.radiant_sender = radiant_sender
        self._radiant_parts = {}
        self._daily_payload: tuple[str, list[bytes] | None] | None = None
        self._daily_quiet = False
        self._persist_warning = ""
        self._daily_busy = False
        self._last_silent_ping: dict[str, float] = {}
        self._no_catch: NoCatchTimer | None = None
        self._no_catch_cycle = 0
        self._last_streak_check = 0.0
        # 连续失败告警：记录每个任务「上次告警时看过的最后一条记录」，避免重复推送、避免在任务已停止后继续推送
        self._streak_marker: dict[str, float] = {}
        self._last_periodic = 0.0
        self._periodic_clock: datetime | None = None
        self._periodic_key = ""
        self._session_seen: str = ""
        self._status_push_attempts: deque[str] = deque(maxlen=128)
        self._start_event: Event | None = None
        self.history_records: deque[AlertRecord] = deque(maxlen=50)
        self.enabled = True
        self.suppressed = 0
        self._mute_until = 0.0

        self._stop_checks = {}
        self._generation = 0
        self._last_run = None
        self._stop_lock = asyncio.Lock()
        # 启动通知和周期通知可能在不同协程中同时触发；串行化整段图文生成与投递，
        # 避免两次调用在第一次完成前都通过状态去重检查。
        self._status_send_lock = asyncio.Lock()

    async def _check_failed_history(self):
        # Read only results written during this monitor's lifetime. Overlap for delayed writes.
        from ..sources.runtime import failed_runs_since
        now = time.time()
        if not self.config().alerts.task_stopped or not self.enabled:
            self._watch_since = self._failure_cursor = now
            return
        if not hasattr(self.state, 'hub'):
            return
        since = max(self._watch_since, self._failure_cursor - 90)
        try:
            runs = await asyncio.to_thread(failed_runs_since, self.state.hub, since, now)
        except (OSError, ValueError, TypeError, AttributeError):
            return
        self._failure_cursor = now
        self._failure_attempts = {k:v for k,v in self._failure_attempts.items() if k > since}
        for run in runs:
            key = f'stop:{run.finish}'
            if (now - run.finish < 5 or key in self._dedupe
                    or self._failure_attempts.get(run.finish, 0) >= 2):
                continue
            event = next((e for e in self.events.recent(100) if e.severity == 'critical'
                          and max(run.start - 1, run.finish - 90) <= e.at.timestamp() <= run.finish + 2), None)
            at = datetime.fromtimestamp(run.finish).astimezone()
            label = self._label(event.action) if event else '自动流任务'
            reason = event.message[:160] if event else '宿主记录本轮执行失败（failed）'
            async with self._stop_lock:
                if key in self._dedupe or not self.enabled or not self.config().alerts.task_stopped:
                    continue
                self._failure_attempts[run.finish] = self._failure_attempts.get(run.finish, 0) + 1
                current = await asyncio.to_thread(self.state.snapshot, max_age=0)
                if (len(current.host_pids) == 1 and current.runtime.phase == 'idle'
                        and current.runtime.finish == run.finish and current.runtime.outcome == 'failed'):
                    evidence = Event(at, 0, '', reason)
                    await self._send(cards.alert_stopped(evidence, label, current), None, kind='stopped',
                                     key=key, critical=True, stop_guard=(tuple(current.host_pids), self._generation, run.finish))
                else:
                    # A new process or a new run must never be presented as the failed scene.
                    await self._send(f'上轮{label}异常结束 · {at:%m-%d %H:%M:%S}\n原因：{reason}\n发「日志」看详情',
                                     None, kind='run_failed', key=key, critical=True)

    def seed_existing_session(self) -> None:
        """把机器人启动前已存在的会话设为已处理，避免重复启动通知。"""
        current = self.events.current
        if current is None:
            return
        self._start_event = Event(
            at=current.started_at,
            pid=current.pid,
            action=current.action,
            message=current.last_message or "由宿主运行态恢复当前任务",
            kind="session_start",
        )
        self._session_seen = _session_key(current.action, current.started_at)
        self._periodic_key = self._session_seen
        self._last_periodic = time.monotonic()

    async def cancel_checks(self):
        pending = list(self._stop_checks.values())
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self._stop_checks.clear()

    async def _check_stop(self, event, label, generation, deadline, pids):
        try:
            await asyncio.sleep(max(0, deadline - time.monotonic()))
            if generation != self._generation or not self.enabled or not self.config().alerts.task_stopped:
                return
            snap = await asyncio.to_thread(self.state.snapshot, max_age=0)
            run = snap.runtime
            if (len(pids) != 1 or tuple(snap.host_pids) != pids or run.phase != 'idle'
                    or run.outcome != 'failed' or not run.start - 1 <= event.at.timestamp() <= run.finish + 2
                    or abs(run.finish - event.at.timestamp()) > 90
                    or generation != self._generation):
                self._suppress('stopped', label, '未确认异常停止：' + run.phase)
                return
            async with self._stop_lock:
                await self._send(cards.alert_stopped(event, label, snap), None, kind='stopped',
                                 key=f'stop:{run.finish}', critical=True, stop_guard=(pids, generation, run.finish))
        except Exception as exc:
            self._suppress('stopped', label, '核实异常：' + type(exc).__name__)
        finally:
            self._stop_checks.pop(generation, None)

    async def observe_run(self, snap) -> None:
        """D1 未给出开始或汇总时，以匹配的活动会话和宿主结果补齐通知。"""
        if not self.enabled or not snap.host_alive or len(snap.host_pids) != 1:
            return
        run, task = snap.runtime, snap.current
        if run.phase == 'running' and task and task.started_at:
            start = task.started_at.timestamp()
            if start < self._monitor_started or start < run.start - 2 or run.paused:
                return
            key = _session_key(task.action, task.started_at)
            if self._observed_task == key:
                return
            self._observed_task = key
            if self._session_seen != key:
                await self.handle_new_events([Event(task.started_at, task.pid, task.action,
                                                    '宿主已确认运行', kind='session_start')])
        elif run.phase == 'idle' and run.finish and run.finish >= self._monitor_started:
            previous = self._start_event
            if not previous or not run.start - 2 <= previous.at.timestamp() <= run.finish:
                return
            self._start_event = None
            self._session_seen = ''
            if run.outcome == 'completed' and self.config().alerts.notify_completion:
                end = datetime.fromtimestamp(run.finish).astimezone()
                event = Event(end, previous.pid, previous.action, '', kind='session_end')
                record = _session_from_event(event, previous, self.history.ledger)
                await self._notify_completion(record, end)

    async def _notify_completion(self, record, end):
        # D1 汇总与宿主结果可能前后到达；仅合并同一轮，不屏蔽下一轮。
        if (not self._start_event and self._last_completion and not record.started_at
                and self._last_completion[0] == record.action
                and abs((end - self._last_completion[1]).total_seconds()) < 5):
            return
        key = 'done:' + _session_key(record.action, record.started_at or end)
        if await self._send(cards.alert_completion(record), None, 'completion', key, False):
            self._last_completion = (record.action, end)

    # -- 事件入口
    async def handle_new_events(self, events: list[Event]) -> None:
        if not self.enabled:
            return
        cfg = self.config()
        deadline = time.monotonic() + 5
        for event in events:
            label = self._label(event.action)
            previous = self._start_event
            if event.kind == 'session_end' and event.severity != 'critical' and previous and previous.action == event.action:
                self._start_event = None
                self._session_seen = ""
                # 清除下一轮的去重基准，但保留局部 previous 用于本轮计时。
            if event.kind == "session_start":
                self._generation += 1
                key = _session_key(event.action, event.at)
                # 同一轮启动在宿主日志中可能出现不同 pid，或时间戳相差几秒。
                # 只要动作相同、上一条启动仍在 30 秒窗口内，就视为同一轮，
                # 不再要求 pid 和完整 ISO 时间戳完全一致。
                repeat_seconds = ((event.at - previous.at).total_seconds()
                                  if previous and previous.action == event.action else None)
                if (previous and previous.action == event.action
                        and repeat_seconds is not None and abs(repeat_seconds) <= 30):
                    if cfg.alerts.periodic_on_start:
                        self._suppress("status_start", label, "同一轮启动去重")
                    continue
                self._start_event = event
                self._session_seen = key
                self._periodic_key = _session_key(event.action, event.at)
                self._last_periodic = time.monotonic()
                await self._send_start_notification(event, label, key)
                continue
            if event.kind in ('session_paused', 'session_resumed'):
                text = ('任务已暂停' if event.kind == 'session_paused' else '任务已恢复') + f' · {label}'
                await self._send(text, None, kind=event.kind, key=f'{event.kind}:{event.pid}:{event.action}', critical=False)
                continue
            if event.kind == "radiant":
                name, cast = parse_radiant_catch(event.message)
                if name:
                    async with self._radiant_lock:
                        await self._send(cards.alert_radiant(name, cast), None, kind='radiant',
                                         key=f'radiant:{event.message[:40]}', critical=True,
                                         radiant_event=event)
                continue
            if event.kind == "failure" or event.severity == "critical":
                if not cfg.alerts.task_stopped:
                    continue
                generation = self._generation
                if generation not in self._stop_checks:
                    pids = tuple(self.state.snapshot(max_age=0).host_pids)
                    self._stop_checks[generation] = asyncio.create_task(
                        self._check_stop(event, label, generation, deadline, pids))
                continue
            if event.kind == "session_end":
                # 任务正常结束：清掉该任务的失败计数标记
                self._streak_marker.pop(event.action, None)
            if event.kind == "session_end" and cfg.alerts.notify_completion:
                record = _session_from_event(event, previous, self.history.ledger)
                if not record.started_at:
                    record.started_at = next((r.started_at for r in reversed(self.events.sessions)
                                              if r.action == event.action and r.ended_at == event.at
                                              and r.started_at and r.started_at < event.at), None)
                if record and not record.abnormal:
                    await self._notify_completion(record, event.at)

    # -- 周期检查（宿主存活 / 连续失败 / 静默 / 日报）
    async def _tick_periodic(self, snap):
        now = time.monotonic()
        cfg = self.config()
        key = _session_key(snap.current.action, snap.current.started_at)
        sample = getattr(snap, 'at', None) or util.now_local()
        if self._periodic_key != key:
            self._periodic_key = key
            self._last_periodic = now
        self._periodic_clock = sample
        if not cfg.alerts.periodic_enabled:
            return
        if not self.enabled or _quiet(cfg, util.now_local()):
            return
        if now - self._last_periodic < max(1, cfg.alerts.periodic_minutes) * 60:
            return
        self._last_periodic = now
        # 仅对同一次到期去重，不阻止同一会话的后续周期。
        await self._send_status('status_periodic', f'{key}:{now}')

    async def _tick_no_catch(self, snap) -> None:
        # 宿主内部暂停不可见，只累计有运行会话且账本可读的时间。
        task = snap.current if self.enabled and self.config().alerts.no_catch is True and snap.host_alive else None
        info = NO_CATCH_TASKS.get(task.action) if task else None
        if not info or not task.started_at:
            self._no_catch = None
            return
        host = self.state.hostcfg.load()
        if not host or not host.no_catch_notify_enabled(info[0]):
            self._no_catch = None
            return
        now = time.monotonic()
        session = (task.pid, task.action, task.started_at)
        timer = self._no_catch
        catches = snap.progress_catches
        if catches is None:
            if timer and timer.session == session:
                timer.elapsed = 0.0
                timer.last = None
            else:
                self._no_catch = None
            return
        if not timer or timer.session != session or catches != timer.catches:
            self._no_catch_cycle += 1
            self._no_catch = NoCatchTimer(session, catches, now)
            return
        if timer.last is not None:
            timer.elapsed += max(0, min(15, now - timer.last))
        timer.last = now
        if timer.elapsed >= NO_CATCH_SECONDS and not timer.notified:
            timer.notified = True
            await self._send(f'{info[1]} · 连续 5 分钟无渔获\n任务仍在运行，请检查钓鱼位置和鱼竿。',
                             None, kind='no_catch', critical=False,
                             key=f'no_catch:{_session_key(task.action, task.started_at)}:{self._no_catch_cycle}')

    async def tick(self) -> None:
        if not self.enabled:
            self._watch_since = self._failure_cursor = time.time()
            self._no_catch = None
            if time.monotonic() >= self._mute_until:
                self.enabled = True
            else:
                return
        cfg = self.config()
        snap = self.state.snapshot()
        # A failed run may close after the first candidate's five-second window.
        run = getattr(snap, 'runtime', None)
        if run and len(snap.host_pids) == 1:
            previous = self._last_run
            if run.phase != 'unknown':
                self._last_run = (snap.host_pids[0], run)
            if (previous and previous[0] == snap.host_pids[0] and previous[1].phase in ('preparing', 'running')
                    and run.phase == 'idle' and run.outcome == 'failed' and cfg.alerts.task_stopped
                    and run.start - 1 <= previous[1].start <= run.finish
                    and self._generation not in self._stop_checks
                    and f'stop:{run.finish}' not in self._dedupe):
                event = next((e for e in self.events.recent(50) if e.severity == 'critical'
                              and run.start - 1 <= e.at.timestamp() <= run.finish + 2), None)
                if event:
                    await self.handle_new_events([event])
        else:
            self._last_run = None
        await self._tick_no_catch(snap)
        now = util.now_local()
        if cfg.daily_report_sent_on == now.date().isoformat():
            self._last_daily = cfg.daily_report_sent_on

        pids = getattr(snap, 'host_pids', ())
        pid = pids[0] if snap.host_alive and len(pids) == 1 else None
        replaced = pid is not None and self._host_pid_prev is not None and pid != self._host_pid_prev
        if self._host_alive_prev and (not snap.host_alive or replaced) and cfg.alerts.host_exit:
            text = (f'MaaPetit 原进程已退出，检测到宿主重新启动。\n时间 {now:%m-%d %H:%M:%S}'
                    if replaced else cards.alert_host_exit(self.events.last_event()))
            await self._send(text, None, kind='host_exit', key=f'host_exit:{self._host_pid_prev}', critical=True)
            self._host_exit_at = now
        if snap.host_alive:
            self._host_exit_at = None
        self._host_pid_prev = pid
        self._host_alive_prev = snap.host_alive
        await self._check_failed_history()
        monotonic_now = time.monotonic()
        if not snap.host_alive:
            self._start_event = None
            self._session_seen = ""
        elif snap.current:
            await self._tick_periodic(snap)

        # 连续失败（30s 一次即可）
        if cfg.alerts.failure_streak and monotonic_now - self._last_streak_check > 30:
            self._last_streak_check = monotonic_now
            # 只有「当前正在跑」的任务才谈连续失败：手动结束后不再复查
            running_action = snap.current.action if snap.current else ""
            for task in snap.tasks:
                action = _action_for_label(task.label)
                if not running_action or action != running_action:
                    continue
                streaks = self.perf.failure_streak(action)
                if streaks < cfg.alerts.streak_threshold:
                    continue
                last = self.perf.last_record(action)
                marker = last.ended_at.timestamp() if last else 0.0
                # 同一批失败记录只推一次；有新失败才再推
                if self._streak_marker.get(action) == marker:
                    continue
                self._streak_marker[action] = marker
                record = next((r for r in reversed(self.events.sessions) if r.abnormal), None)
                await self._send(
                    cards.alert_streak(task.label, streaks, _trim_reason(record.reason if record else "")),
                    None,
                    kind="streak",
                    key=f"streak:{action}",
                    critical=False,
                )

        # 静默任务
        if cfg.alerts.silent_task and snap.current:
            silent_minutes = (now - snap.current.last_event_at).total_seconds() / 60
            if silent_minutes >= cfg.alerts.silent_minutes:
                key = f"silent:{snap.current.action}"
                last_sent = self._last_silent_ping.get(key, 0)
                if monotonic_now - last_sent > cfg.alerts.silent_minutes * 60:
                    self._last_silent_ping[key] = monotonic_now
                    await self._send(
                        cards.alert_silent(snap.current_label, int(silent_minutes)),
                        None,
                        kind="silent",
                        key=key,
                        critical=False,
                    )

        await self._tick_daily()

    async def _tick_daily(self) -> None:
        cfg = self.config()
        now = util.now_local()
        today = now.date().isoformat()
        target = util.parse_hhmm(cfg.ui.report_time, now.time().replace(hour=6, minute=0, second=0, microsecond=0))
        if (self._daily_busy or not self.enabled or not cfg.alerts.daily_report
                or now.time() < target or today in (self._last_daily, cfg.daily_report_sent_on)):
            return
        if today != self._retry_day:
            self._retry_day = today
            self._retry_at, self._retry_delay = 0.0, 30
            self._daily_parts.clear()
            self._daily_payload = None
            self._daily_quiet = False
        if _quiet(cfg, now):
            if not self._daily_quiet:
                self._suppress("daily", "日报将在免打扰结束后补发", "静默抑制")
                self._daily_quiet = True
            return
        self._daily_quiet = False
        if time.monotonic() < self._retry_at:
            return
        self._daily_busy = True
        try:
            sent = await self._send_daily()
        except Exception as exc:
            self.history_records.append(AlertRecord(now, "daily", "日报生成失败", status="发送失败", detail=type(exc).__name__))
            sent = False
        finally:
            self._daily_busy = False
        if not sent:
            self._retry_at = time.monotonic() + self._retry_delay
            self._retry_delay = min(1800, self._retry_delay * 2)
            return
        self._last_daily = today
        self._daily_payload = None
        self._daily_parts.clear()
        self._daily_account = ''
        self._retry_at = 0.0
        self._persist_warning = ""
        if self.config_store is not None:
            try:
                self.config_store.update(daily_report_sent_on=today)
            except Exception:
                self._persist_warning = "；日期保存失败，重启后可能重复"

    def daily_status(self) -> str:
        cfg = self.config()
        if not cfg.alerts.daily_report:
            return "已关闭"
        wait = max(0, int(self._retry_at - time.monotonic()))
        detail = f"本机 {cfg.ui.report_time} · 最近成功 {self._last_daily or '未记录'}"
        if self._daily_quiet:
            detail += " · 等待免打扰结束"
        elif wait:
            detail += f" · {wait} 秒后重试"
        return detail + self._persist_warning

    def _suppress(self, kind, text, reason):
        self.suppressed += 1
        self.history_records.append(AlertRecord(util.now_local(), kind, text, status=reason))

    async def _send_start_notification(self, event: Event, label: str, session_key: str) -> bool:
        cfg = self.config()
        if not cfg.alerts.periodic_on_start:
            self._suppress('status_start', f'任务已启动 · {label}', '启动通知已关闭')
            return False
        return await self._send_status('status_start', session_key)

    async def _send_status(self, kind: str, session_key: str, dedupe_key: str = '') -> bool:
        # 把状态文字和截图视为一个不可分割的投递单元；并发调用时第二次
        # 必须等待第一次完成后再由 _send 的状态记录判定为重复。
        async with self._status_send_lock:
            return await self._send_status_locked(kind, session_key, dedupe_key)

    async def _send_status_locked(self, kind: str, session_key: str, dedupe_key: str = '') -> bool:
        cfg = self.config()
        key = dedupe_key or f'{kind}:{session_key}'
        # _send() 会在投递完成后写入 _dedupe；在截图前再次检查，避免
        # 并发等待者已经知道上一条成功后仍重复抓取一张截图。
        if key in self._dedupe:
            self._suppress(kind, '', '去重')
            return False
        if not self.enabled or (kind == 'status_start' and not cfg.alerts.periodic_on_start):
            return False
        snap = self.state.snapshot(max_age=0) if kind == 'status_start' else self.state.snapshot()
        text = cards.status_card(snap)
        if kind == 'status_start' and self._start_event and not snap.current:
            text = f'{self._label(self._start_event.action)} 已启动\n' + text
        if _quiet(cfg, util.now_local()):
            self._suppress(kind, text, "静默抑制")
            return False
        images = None
        detail = "截图已关闭"
        if cfg.ui.screenshot_enabled and cfg.alerts.status_screenshot:
            detail = "截图服务不可用"
            if self.shots is not None:
                try:
                    shot = await self.shots.capture(fresh=True) if kind == 'status_start' else await self.shots.capture()
                    if shot.ok and shot.jpeg and getattr(shot, 'source', 'screen') == 'screen':
                        images = [shot.jpeg]
                        detail = f"全屏 · {getattr(shot, 'captured_at', '')}"
                    else:
                        detail = getattr(shot, 'reason', '') or '无实时画面'
                except Exception as exc:
                    detail = f"截图失败：{type(exc).__name__}"
        cfg = self.config()
        if not self.enabled or (kind == 'status_periodic' and not cfg.alerts.periodic_enabled) or (kind == 'status_start' and not cfg.alerts.periodic_on_start):
            return False
        if not cfg.ui.screenshot_enabled or not cfg.alerts.status_screenshot:
            images, detail = None, '截图已关闭'
        if kind == 'status_periodic' and self.round_reply:
            frame = images[0] if images else None
            try:
                reply = await asyncio.to_thread(self.round_reply, frame)
                cfg = self.config()
                if not self.enabled or not cfg.alerts.periodic_enabled:
                    return False
                if frame and not (cfg.ui.screenshot_enabled and cfg.alerts.status_screenshot):
                    reply = await asyncio.to_thread(self.round_reply, None)
                    detail = '截图已关闭'
                text, images = reply.text, reply.images or None
                detail = ('本轮统计图 · ' if images else '本轮文字 · ') + detail
            except Exception as exc:
                images = None
                detail = f'本轮图生成失败，回退文字 · {type(exc).__name__}'
        key = dedupe_key or f'{kind}:{session_key}'
        sent = await self._send(text, images, kind, key, False, detail, snapshot=snap,
                                session_key=f'{kind}:{session_key}')
        if kind == 'status_periodic' and not sent and images:
            return await self._send(text, None, kind, f'{key}:fallback', False,
                                    f'{detail} · 附件未送达，改发文字', snapshot=snap,
                                    session_key=f'{kind}:{session_key}:fallback')
        return sent

    async def _send_daily(self) -> bool:
        """早上推送「昨日」钓鱼数据与长图（06:00 统计日口径，与 /昨日统计 同源）。"""
        day = util.stat_day() - timedelta(days=1)
        raw = self.history.ledger.doc()
        if self._daily_payload is not None and self._daily_parts:
            account = self.history.ledger.stats(raw=raw).account if raw else ''
            if self._daily_account != account or util.stat_day() != day + timedelta(days=1):
                # 不向新账号或新统计日重发旧的图文分段。
                self._daily_parts.clear()
                self._daily_payload = None
                self._daily_account = ''
            else:
                return await self._send(*self._daily_payload, "daily", f"daily:{day}", False)
        if raw is None:
            self.history_records.append(AlertRecord(util.now_local(), 'daily', '日报暂缓', status='发送失败', detail='账本暂不可用'))
            return False
        stat = self.history.fishing_day(day, raw=raw)
        if stat.issue:
            self.history_records.append(AlertRecord(util.now_local(), "daily", "日报暂缓", status="发送失败", detail=stat.issue))
            return False
        prev = self.history.fishing_day(day - timedelta(days=1), raw=raw)
        if prev.issue:
            return False
        text = cards.daily_fishing_text(stat, prev if prev.sessions else None, title="日报")
        images: list[bytes] = []
        if stat.sessions:
            from ..sources.ledger import LedgerFish

            ledger = getattr(self.history, "ledger", None)
            profit = (
                ledger.estimate(
                    [LedgerFish(k, int(v.get("count") or 0), str(v.get("rarity") or ""))
                     for k, v in stat.fish.items()],
                    max(stat.minutes, 0.1),
                )
                if ledger is not None
                else None
            )
            images.append(
                fishing_card.render_fishing_day(
                    stat,
                    self.history.fishing_series(5, end=day, raw=raw),
                    ledger.stats(raw=raw),
                    prev if prev.sessions else None,
                    title="昨日钓鱼统计",
                    profit=profit,
                )
            )
        self._daily_payload = (text, images or None)
        self._daily_account = self.history.ledger.stats(raw=raw).account
        return await self._send(text, images or None, "daily", f"daily:{day}", False)

    # -- 发送与去重
    async def _send(
        self,
        text: str,
        images: list[bytes] | None,
        kind: str,
        key: str,
        critical: bool,
        detail: str = "",
        sender=None,
        snapshot=None,
        session_key: str = "",
        radiant_event: Event | None = None,
        stop_guard=None,
    ) -> bool:
        cfg = self.config()
        now = util.now_local()
        if not self.enabled and kind != 'test':
            self._suppress(kind, text, '静默抑制')
            return False
        if not critical and _quiet(cfg, now):
            self._suppress(kind, text, '静默抑制')
            return False
        if kind == 'status_periodic' and key in self._status_push_attempts:
            return False
        if kind == 'status_periodic':
            self._status_push_attempts.append(key)
        cutoff = time.monotonic() - max(1, cfg.alerts.dedupe_minutes) * 60
        self._dedupe = {k: v for k, v in self._dedupe.items() if v > cutoff}
        if key in self._dedupe:
            self._suppress(kind, text, '去重')
            return False
        if radiant_event is not None:
            detail = '纯文字'
            if cfg.alerts.radiant_use_host_screenshot:
                try:
                    png = await self.radiant_locator.locate(self.events, radiant_event, cfg.alerts)
                    if png:
                        images, detail = [png], '宿主截图'
                    else:
                        detail = '纯文字：宿主截图不可用'
                except Exception as exc:
                    detail = f'纯文字：宿主截图失败 {type(exc).__name__}'
        fallback = radiant_event is not None and not images
        if (kind == 'stopped' or fallback) and self.shots is not None and self.config().ui.screenshot_enabled:
            try:
                shot = await asyncio.wait_for(self.shots.capture(fresh=True), timeout=5)
                if shot.ok and shot.source == 'screen' and shot.jpeg and self.config().ui.screenshot_enabled:
                    images = [shot.jpeg]
                    if fallback:
                        detail = '全屏回退'
                elif fallback:
                    detail = '纯文字：全屏不可用'
            except Exception as exc:
                detail = ('纯文字：' if fallback else '') + f'截图失败：{type(exc).__name__}'
        if stop_guard:
            check = await asyncio.to_thread(self.state.snapshot, max_age=0)
            if (not self.enabled or not self.config().alerts.task_stopped or check.runtime.phase != 'idle'
                    or (tuple(check.host_pids), self._generation, check.runtime.finish) != stop_guard):
                return False
            if not self.config().ui.screenshot_enabled:
                images = None
        record = AlertRecord(now, kind, text, detail=detail, intent=session_key)
        if session_key and kind in ('status_start', 'status_periodic'):
            record = self._claim_status(record, text, detail) if session_key not in self._dedupe else None
            if record is None:
                return False
        else:
            self.history_records.append(record)
        try:
            if kind == "daily" and self.daily_sender:
                record.sent = bool(await self.daily_sender(text, images, delivered=self._daily_parts))
            elif radiant_event is not None and self.radiant_sender:
                self._radiant_parts = {k: v for k, v in self._radiant_parts.items() if v[0] > cutoff}
                _, done = self._radiant_parts.setdefault(key, (time.monotonic(), set()))
                async def screen_after_failure():
                    if not self.enabled or not self.shots or not self.config().ui.screenshot_enabled:
                        return None
                    frame = await asyncio.wait_for(self.shots.capture(fresh=True), timeout=5)
                    if (self.enabled and self.config().ui.screenshot_enabled and frame.ok
                            and frame.source == 'screen' and frame.jpeg):
                        record.detail = '宿主附件失败，改用即时全屏'
                        return frame.jpeg
                    return None

                options = {'fallback': screen_after_failure} if detail == '宿主截图' else {}
                if detail == '全屏回退':
                    options['screen'] = True
                    if not self.config().ui.screenshot_enabled:
                        images = None
                        record.detail = '纯文字：远程截图已关闭'
                record.sent = await self.radiant_sender(text, images, delivered=done, radiant=True, **options)
                if not record.sent and images and done:
                    record.sent = await self.radiant_sender(text, None, delivered=done, radiant=True)
                if record.sent:
                    if images and any((recipient, 'image', 0) not in done
                                      for recipient, part, _ in done if part == 'text'):
                        record.detail = ('部分收件人附件发送失败' if any(p == 'image' for _, p, _ in done)
                                         else '纯文字：附件发送失败')
                    self._radiant_parts.pop(key, None)
            elif sender is not None:
                record.sent = bool(await sender(text, images))
            elif self.send:
                try:
                    record.sent = await self.send(text, images) is not False
                except Exception:
                    if not (radiant_event and images):
                        raise
                    record.sent = False
                if radiant_event and images and not record.sent:
                    record.detail = '纯文字：附件发送失败'
                    record.sent = await self.send(text, None) is not False
        except Exception as exc:
            record.detail = f"{detail} {type(exc).__name__}: {exc}".strip()[:180]
        record.status = "发送成功" if record.sent else "发送失败"
        if radiant_event and record.sent and '附件发送失败' in (record.detail or ''):
            record.status = '文字已发送，附件未确认'
        if record not in self.history_records:
            self.history_records.append(record)
        if record.sent:
            self._dedupe[key] = time.monotonic()
        elif not record.detail:
            record.detail = "未确认送达，请检查白名单、QQ 通道及日志"
        return record.sent

    def _claim_status(self, record, text, detail):
        session = (record.kind, record.intent)
        previous = next((r for r in reversed(self.history_records)
                         if (r.kind, r.intent) == session and r.status in ('已排队', '发送成功')), None)
        if previous and previous.status == '已排队':
            self._suppress(record.kind, text, '去重')
            return None
        if previous:
            for index, item in enumerate(self.history_records):
                if item is previous:
                    record.sent = True
                    record.status = '发送成功'
                    self.history_records[index] = record
                    break
            self._suppress(record.kind, text, '去重')
            return None
        self.history_records.append(record)
        return record

    async def send_test(self) -> bool:
        """经 QQ 实际通道发送；日报使用原批量通道，其余使用普通发送器。"""
        sender = self.daily_sender or self.send
        if sender is None:
            return False
        text = '🔔 测试告警：如果你在 QQ 收到这条，说明推送通道正常。'
        try:
            ok = bool(await sender(text, None))
        except Exception as exc:
            self.history_records.append(AlertRecord(util.now_local(), 'test', text, status='发送失败', detail=type(exc).__name__))
            return False
        self.history_records.append(AlertRecord(util.now_local(), 'test', text, sent=ok,
                                                status='发送成功' if ok else '发送失败',
                                                detail='推送通道实测' if ok else '未确认送达，请检查白名单和 QQ 连接'))
        return ok

    def _label(self, action: str) -> str:
        host = self.state.hostcfg.load()
        return action_label(action, host.labels if host else None)

    # -- 测试/控制台
    def recent(self) -> list[dict[str, object]]:
        return [r.as_dict() for r in reversed(self.history_records)]

    async def handle_runtime_transitions(self, transitions) -> None:
        if not self.enabled:
            return
        for kind, stamp, session in transitions:
            phase = 'session_paused' if kind == 'paused' else 'session_resumed'
            label = self._label(self.events.current.action) if self.events.current else '当前任务'
            text = ('任务已暂停' if kind == 'paused' else '任务已恢复') + f' · {label}'
            await self._send(text, None, kind=phase, key=f'{phase}:{session[0]}:{session[1]}:{int(stamp)}', critical=False)

    def mute(self, seconds: int = 1800) -> None:
        self.enabled = False
        self._mute_until = time.monotonic() + seconds

    def unmute(self) -> None:
        self.enabled = True


def _trim_reason(text: str) -> str:
    """把失败现场 JSON 压成一句人话。"""
    if not text:
        return ""
    raw = text.strip()
    if raw.startswith("{"):
        try:
            import json

            data = json.loads(raw)
            reason = str(data.get("reason") or data.get("detail") or "").strip()
            if reason:
                return reason[:80]
        except (ValueError, TypeError):
            pass
    raw = raw.replace("失败现场：", "").strip()
    return raw[:80]


def _session_from_event(event: Event, previous=None, ledger=None):
    from ..sources.events import parse_session_summary
    from .state import task_category

    start, end = None, event.at
    if previous and previous.action == event.action and previous.pid == event.pid and previous.at < end:
        start = previous.at
    if ledger and task_category(event.action) == 'fishing':
        session = ledger.last_session()
        aliases = {'MaaPetit_FishingBazaarBridge': 'MaaPetit_BazaarBridgeFishing',
                   'MaaPetit_BazaarFishing': 'MaaPetit_BazaarBridgeFishing'}
        action = aliases.get(event.action, event.action)
        if (session and session.started_at and session.ended_at
                and action in ('MaaPetit_Fishing', session.action)
                and abs(session.ended_at.timestamp() - end.timestamp()) <= 30
                and (not start or session.ended_at.timestamp() > start.timestamp())):
            start, end = session.started_at, session.ended_at
    return parse_session_summary(event.action, event.message, end, start)


def _action_for_label(label: str) -> str:
    from ..sources.events import ACTION_LABELS

    for action, text in ACTION_LABELS.items():
        if text == label:
            return action
    return label
