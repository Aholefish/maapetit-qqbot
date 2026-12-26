"""指令执行：把路由结果翻译成回复文案与图片。"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from .. import util
from ..render import cards, fishing_card
from ..sources import EventStream, HistoryIndex, HostConfigSource, PerfSource, SourceHub, StatsSource
from ..sources.events import action_label
from ..sources.ledger import LedgerFish
from .context import ContextStore, Turn
from .router import Route, route
from .shots import ShotService
from .state import LiveState, RoundStats
from .scheduled_stop import Plan, Schedule, command as scheduled_command, deadline as scheduled_deadline, identity as scheduled_identity
from .host_status import phase_of
from ..win32.hotkey import HotkeyError, send_start_hotkey

STOP_DEGRADE = 'QQ 停止未启用，请在控制台「设置 → 运行控制」开启白名单 QQ 停止并保存。'
PAUSE_DEGRADE = "宿主没有对外开放暂停通道，暂不支持远程暂停/恢复；请在 MXU 操作。"
NO_CONTEXT = "没有可展开的内容。先发 /日志 或 /状态 试试。"


@dataclass
class Reply:
    text: str
    images: list[bytes] = field(default_factory=list)
    intent: str = ""
    confidence: float = 0.0
    full_text: str = ""
    truncated_hint: bool = False
    async_note: str = ""

    def __post_init__(self) -> None:
        if not self.full_text:
            self.full_text = self.text


class CommandEngine:
    def __init__(
        self,
        hub: SourceHub,
        events: EventStream,
        perf: PerfSource,
        stats: StatsSource,
        hostcfg: HostConfigSource,
        history: HistoryIndex,
        state: LiveState,
        shots: ShotService,
        config_provider: Callable[[], object],
    ) -> None:
        self.hub = hub
        self.events = events
        self.perf = perf
        self.stats = stats
        self.hostcfg = hostcfg
        self.history = history
        self.state = state
        self.shots = shots
        self.config = config_provider
        self.contexts = ContextStore()
        self.last_routes: list[Route] = []
        self._start_lock = asyncio.Lock()
        self._last_start_at = 0.0
        self._stop_lock = self._start_lock  # Do not overlap opposing hotkey requests.
        self._last_stop_at = None
        self.schedule = Schedule()

    async def handle(self, text: str, conv_id: str = "default") -> Reply:
        # 二次确认：/停止 后回复「确认」
        normalized = text.strip().replace(" ", "")
        if normalized in ("确认", "确认停止", "确认。") and self.contexts.pending_stop(conv_id):
            return self._reply(
                conv_id, Reply(STOP_DEGRADE, intent="stop", confidence=1.0), route_text="确认"
            )

        scheduled = scheduled_command(text)
        if scheduled is not None:
            reply = await self._scheduled_command(scheduled, conv_id)
            return self._reply(conv_id, reply, route_text=text)

        routed = route(text)
        self.last_routes.append(routed)
        if len(self.last_routes) > 100:
            self.last_routes = self.last_routes[-50:]

        if routed.intent == "help" and routed.confidence == 0.0:
            return self._reply(conv_id, Reply(cards.NOT_UNDERSTOOD, intent="help", confidence=0.0), routed.matched)

        try:
            if routed.intent in ('harvest_shore', 'harvest_insect'):
                from ..sources.harvest import HarvestError, read_totals
                from ..render.harvest_card import render_harvest
                kind = routed.intent.removeprefix('harvest_')
                try:
                    totals = await asyncio.to_thread(read_totals, self.history.ledger, kind)
                    reply = Reply('', images=[await asyncio.to_thread(render_harvest, kind, totals)])
                except HarvestError as exc:
                    reply = Reply(str(exc))
                except Exception:
                    reply = Reply('收获账本暂不可用：图片生成失败')
            elif routed.intent == "remote_start":
                if text.strip() not in ('启动', '/启动'):
                    reply = Reply('请单独发送 /启动，不接受带参数或模糊的启动请求。')
                else:
                    reply = await self._remote_start(conv_id)
            elif routed.intent == "status":
                reply = await self._status()
                plan = self.schedule.pending
                if plan and plan.owner == conv_id:
                    reply.text += '\n' + plan.summary()
                    reply.full_text += '\n' + plan.summary()
            elif routed.intent == "log":
                count = int(routed.arg or 10)
                reply = self._log(count)
            elif routed.intent == "screenshot":
                reply = await self._screenshot(routed)
            elif routed.intent == "stats":
                reply = await asyncio.to_thread(self._stats)
            elif routed.intent == "fishing_daily":
                reply = await asyncio.to_thread(self._fishing_daily)
            elif routed.intent == "fishing_yesterday":
                reply = await asyncio.to_thread(self._fishing_yesterday)
            elif routed.intent == "fishing_round":
                reply = await self._manual_round()
            elif routed.intent == "fishing_last":
                reply = await asyncio.to_thread(self._fishing_last)
            elif routed.intent == "tasks":
                reply = self._tasks()
            elif routed.intent == "report":
                reply = self._report(routed)
            elif routed.intent == "detail":
                reply = self._detail(conv_id)
            elif routed.intent == "stop":
                reply = await self._stop(conv_id, routed)
            elif routed.intent in ("pause", "resume"):
                reply = Reply(PAUSE_DEGRADE, intent=routed.intent, confidence=routed.confidence)
            else:
                reply = Reply(cards.HELP_TEXT, intent="help", confidence=1.0)
        except Exception as exc:  # 降级而非崩溃（PRD 抗更新）
            reply = Reply(f"😵 处理这条指令时出错了：{exc}\n可到控制台「诊断」查看数据源状态。", intent=routed.intent)
        reply.intent = routed.intent
        reply.confidence = routed.confidence
        return self._reply(conv_id, reply, routed.matched)

    async def _start_gate(self, conv_id: str, local: bool = False) -> tuple[str, tuple[int, ...]]:
        cfg = self.config()
        if not local and not cfg.is_allowed(openid=conv_id):
            return '启动仅允许白名单 QQ 私聊使用。', ()
        if not local and cfg.ui.remote_start_enabled is not True:
            return '启动功能未开启，请先在本机控制台配置开始任务快捷键。', ()
        snap = await asyncio.to_thread(self.state.snapshot, max_age=0)
        pids = tuple(sorted(snap.host_pids))
        if not snap.host_alive or len(pids) != 1:
            return '宿主未运行或存在多个宿主，未发送快捷键。', ()
        phase = phase_of(snap)
        if phase != 'idle':
            if phase in ('preparing', 'running', 'paused', 'stopping'):
                return '宿主正在运行或准备任务，禁止发送快捷键。', ()
            return '无法确认宿主自动流空闲，未发送快捷键。', ()
        cfg = self.config()
        if (not local and not cfg.is_allowed(openid=conv_id)) or (not local and cfg.ui.remote_start_enabled is not True):
            return '启动权限或配置已变化，未发送快捷键。', ()
        return '', (pids[0], getattr(snap, 'host_born', 0))

    async def _remote_start(self, conv_id: str, local: bool = False) -> Reply:
        if self._start_lock.locked():
            return Reply('已有启动请求正在处理，未重复发送。')
        async with self._start_lock:
            if self._last_start_at and time.monotonic() - self._last_start_at < 8:
                return Reply('启动请求冷却中，请等待 8 秒后再试，未重复发送。')
            error, pids = await self._start_gate(conv_id, local=local)
            if error:
                return Reply(error)
            hotkey = self.config().ui.remote_start_hotkey
            await asyncio.sleep(0.3)
            error, fresh_pids = await self._start_gate(conv_id, local=local)
            if error or fresh_pids != pids or hotkey != self.config().ui.remote_start_hotkey:
                return Reply(error or '宿主或配置发生变化，已取消启动。')
            self._last_start_at = time.monotonic()
            try:
                await asyncio.to_thread(send_start_hotkey, hotkey)
            except (HotkeyError, OSError) as exc:
                return Reply(f'未确认快捷键发送成功，未自动重试。{exc}')
            for _ in range(10):
                await asyncio.sleep(0.5)
                snap = self.state.snapshot(max_age=0)
                if tuple(snap.host_pids) != (pids[0],) or getattr(snap, 'host_born', 0) != pids[1]:
                    break
                if phase_of(snap) == 'running':
                    return Reply('已确认宿主开始任务' + (f' · {snap.current_label}' if snap.current_label else ''))
            return Reply('开始任务快捷键已发送一次，暂未确认任务启动。请检查宿主全局快捷键、当前自动流及权限，机器人不会自动重发。')

    # ---------------------------------------------------------- 各指令
    async def _status(self) -> Reply:
        snap = await asyncio.to_thread(self.state.snapshot, max_age=0)
        reply = Reply(cards.status_card(snap), intent='status')
        if self.shots is None or not self.config().ui.screenshot_enabled:
            return reply
        try:
            shot = await self.shots.capture()
            if shot.ok and shot.source == 'screen' and shot.jpeg and self.config().ui.screenshot_enabled:
                reply.images.append(shot.jpeg)
        except Exception:
            reply.text += '\n全屏截图暂不可用。'
        return reply

    def _log(self, count: int) -> Reply:
        count = max(1, min(50, count))
        host = self.hostcfg.load()
        events = self.events.recent(count)
        text = cards.log_card(events, count, host.labels if host else None)
        return Reply(text)

    async def _screenshot(self, routed: Route) -> Reply:
        shot = await self.shots.capture(fresh=True)
        if shot.ok and shot.jpeg and self.config().ui.screenshot_enabled:
            return Reply(shot.caption, images=[shot.jpeg], intent="screenshot")
        return Reply(shot.caption or shot.reason, intent="screenshot")

    def _stats(self) -> Reply:
        snap = self.state.snapshot()
        raw = self.history.ledger.doc()
        stats = self.history.ledger.stats(raw=raw) if raw else None
        if stats is None or stats.issue:
            return Reply(cards.stats_card(stats, snap), intent="stats")
        profit = self._profit(
            [LedgerFish(f.name, f.count, f.rarity, f.radiant) for f in stats.fish],
            float(stats.duration_secs or 0) / 60,
        )
        text = cards.stats_card(stats, snap, profit)
        series = self.history.fishing_series(5, raw=raw)
        image = fishing_card.render_fishing_total(stats, series, profit=profit,
                                                  modes=self.history.mode_catches(raw))
        return Reply(text, images=[image], intent="stats")

    def _profit(self, fish, minutes: float):
        ledger = getattr(self.history, "ledger", None)
        if ledger is None or not fish:
            return None
        return ledger.estimate(fish, max(minutes, 0.1))

    def _fishing_daily(self) -> Reply:
        return self._day_report(util.stat_day(), "今日")

    def _fishing_yesterday(self) -> Reply:
        return self._day_report(util.stat_day() - timedelta(days=1), "昨日")

    def _day_report(self, day: date, title: str) -> Reply:
        """某统计日的钓鱼摘要 + 长图（今日 / 昨日 / 早报共用同一口径）。"""
        raw = self.history.ledger.doc()
        if raw is None:
            return Reply(f"{title} · 账本暂不可用，请稍后重试", intent='fishing_daily')
        stat = self.history.fishing_day(day, raw=raw)
        prev = self.history.fishing_day(day - timedelta(days=1), raw=raw)
        profit = self._profit(
            [LedgerFish(k, int(v.get("count") or 0), str(v.get("rarity") or ""))
             for k, v in stat.fish.items()],
            stat.minutes,
        )
        text = cards.daily_fishing_text(
            stat, prev if prev.sessions else None, title=title, profit=profit
        )
        if not stat.sessions:
            # 没有场次：只回文字，不发空图
            return Reply(text, intent="fishing_daily")
        series = self.history.fishing_series(5, end=day, raw=raw)
        total = self.history.ledger.stats(raw=raw)
        image = fishing_card.render_fishing_day(
            stat,
            series,
            total,
            prev if prev.sessions else None,
            title=f"{title}钓鱼统计",
            profit=profit,
        )
        return Reply(text, images=[image], intent="fishing_daily")

    def _fishing_last(self) -> Reply:
        """最近一场已结束的钓鱼：仅读取宿主账本。"""
        ledger = getattr(self.history, "ledger", None)
        session = ledger.last_session() if ledger is not None else None
        if session is not None and not session.issue:
            stats = RoundStats(
                active=False,
                finished=True,
                category="fishing",
                label=action_label(session.action),
                started_at=session.started_at,
                elapsed_seconds=session.duration_secs,
                catches=session.catches,
                casts=session.casts,
                gold=session.gold,
                purple=session.purple,
                radiant=session.radiant,
                radiant_fish=dict(session.radiant_fish),
                status=session.status,
                note=session.stop_reason,
                profit=ledger.estimate(session.fish, max(session.minutes, 0.1)),
                fish=[(item.name, item.count) for item in sorted(session.fish, key=lambda x: -x.count)],
                fish_meta=self._fish_meta(session),
            )
        else:
            reason = "账本暂不可用，请稍后重试" if ledger is None or ledger.doc() is None else "账本中没有已结束的钓鱼场次"
            return Reply(f"上轮\n\n{reason}", intent="fishing_last")
        if session.issue:
            return Reply(f"上轮 · {session.issue}", intent="fishing_last")
        text = cards.round_text(stats)
        meta = self._fish_meta(session)
        return Reply(
            text,
            images=[
                fishing_card.render_prev_round(stats, meta, getattr(stats, "profit", None))
            ],
            intent="fishing_last",
        )

    async def _manual_round(self) -> Reply:
        stats = self.state.round_stats()
        screenshot = None
        if stats.active and stats.category == 'fishing' and stats.catches and self.shots and self.config().ui.screenshot_enabled:
            try:
                shot = await self.shots.capture(fresh=True)
                if shot.ok and shot.source == 'screen' and self.config().ui.screenshot_enabled:
                    screenshot = shot.jpeg
            except Exception:
                pass  # 抓图异常时仍发送完整统计卡
        return await asyncio.to_thread(self._render_round, stats, screenshot)

    def _fishing_round(self, screenshot: bytes | None = None) -> Reply:
        return self._render_round(self.state.round_stats(), screenshot, periodic=True)

    @staticmethod
    def _render_round(stats: RoundStats, screenshot: bytes | None, *, periodic=False) -> Reply:
        text = cards.round_text(stats, periodic=periodic)
        images: list[bytes] = []
        # 只有钓鱼任务才发长图；做菜/常驻辅助等发文字，避免给出错误图片
        if getattr(stats, "category", "fishing") == "fishing" and stats.catches:
            images.append(
                fishing_card.render_round(
                    stats, stats.fish_meta, stats.profit, screenshot=screenshot
                )
            )
        return Reply(text, images=images, intent="fishing_round")

    @staticmethod
    def _fish_meta(session) -> dict[str, dict[str, object]]:
        return {item.name: {"rarity": item.rarity} for item in session.fish}

    def _tasks(self) -> Reply:
        snap = self.state.snapshot()
        host = self.hostcfg.load()
        return Reply(cards.tasks_card(snap, host.labels if host else None))

    def _report(self, routed: Route) -> Reply:
        # 周报=近 7 个统计日；日报默认昨天（与早报一致），「报表 今天」才看当天
        if routed.arg == "weekly":
            report = self.history.report(7)
            if report.get('issue'):
                return Reply(f"周报 · {report['issue']}", intent='report')
            text = cards.report_card(report, "周报")
            from ..render.charts import render_trend
            images = [render_trend(report["current"], title="近 7 个统计日 · 钓鱼周报")] if report["current"] else []
            return Reply(text, images=images, intent="report")
        today = routed.arg == "today"
        day = util.stat_day() if today else util.stat_day() - timedelta(days=1)
        reply = self._day_report(day, "今日" if today else "昨日")
        reply.intent = "report"
        return reply

    def _detail(self, conv_id: str) -> Reply:
        ctx = self.contexts.get(conv_id)
        last = ctx.last()
        if last is None or not last.full_text:
            return Reply(cards.NOT_UNDERSTOOD if last is None else NO_CONTEXT, intent="detail")
        return Reply(last.full_text, intent="detail")

    async def _scheduled_command(self, arg, owner):
        cfg = self.config()
        if not cfg.is_allowed(openid=owner):
            return Reply('定时停止仅允许白名单 QQ 私聊使用。')
        if self._stop_lock.locked():
            return Reply('正在执行启动或停止操作，请稍后再试。')
        async with self._stop_lock:
            old = self.schedule.pending
            if old and old.owner != owner:
                return Reply('已有其他用户的预约，仅创建者可管理。')
            if arg == '定时':
                return Reply(old.summary() if old else '当前没有定时停止预约。')
            try:
                if arg == '取消定时':
                    if not old:
                        return Reply('当前没有定时停止预约。')
                    self.schedule.save()
                    return Reply('已取消定时停止，当前任务不受影响。')
                due = scheduled_deadline(arg, util.now_local()).timestamp()
                error, target = self._stop_gate(owner)
                if error:
                    return Reply(error)
                if not target[7] or not target[5]:
                    return Reply('无法确认宿主或自动流开始时间，未设置预约。')
                plan = Plan(owner, due, scheduled_identity(target), target[1])
                summary = plan.summary()
                self.schedule.save(plan)
            except (ValueError, OverflowError):
                return Reply('时间格式无效，请发送 /停止 5小时 或 /停止 01:00，未执行停止。')
            except OSError:
                return Reply('定时停止保存失败，未更改原预约。')
            prefix = '已更新，原' + old.summary() + '\n新' if old else '已设置'
            return Reply(f'{prefix}{summary}\n当前任务：{action_label(plan.action)}，仅本轮有效。发送 /取消定时 可取消。')

    async def tick_schedule(self):
        plan = self.schedule.pending
        if not plan or self._stop_lock.locked():
            return None
        async with self._stop_lock:
            if self.schedule.pending is not plan:
                return None
            elapsed = util.now_local().timestamp() - plan.due
            if elapsed < 0:
                cfg = self.config()
                snap = self.state.snapshot()
                if not (cfg.ui.stop_hotkey_enabled and cfg.ui.remote_stop_enabled and cfg.is_allowed(openid=plan.owner)):
                    reason = '停止权限已关闭'
                elif not snap.host_alive or list(snap.host_pids) != [plan.target[0]] or snap.host_born != plan.target[1]:
                    reason = '宿主已退出或发生变化'
                elif phase_of(snap) == 'idle' or (snap.runtime.start and snap.runtime.start != plan.target[2]):
                    reason = '原任务已结束或更换'
                else:
                    return None
                self.schedule.save()
                return plan.owner, f'{reason}，已取消定时停止。'
            # 先持久化消费；失败时绝不发键。持锁至停止确认，避免与手动请求竞争。
            self.schedule.save()
            if elapsed > 60:
                return plan.owner, '定时停止已过期，未补发快捷键。'
            reply = await self._execute_stop(plan.owner, plan=plan)
            return plan.owner, '定时停止：' + reply.text

    def _stop_gate(self, conv_id, local: bool = False, scheduled=False):
        cfg = self.config()
        if cfg.ui.stop_hotkey_enabled is not True:
            return '停止快捷键已关闭，请在控制台「设置 → 运行控制」启用。', None
        if not local and cfg.ui.remote_stop_enabled is not True:
            return STOP_DEGRADE, None
        if not local and not cfg.is_allowed(openid=conv_id):
            return '停止仅允许白名单 QQ 私聊使用。', None
        snap = self.state.snapshot(max_age=0)
        if not snap.host_alive or len(snap.host_pids) != 1:
            return '宿主未运行或存在多个宿主，未发送快捷键。', None
        uncertain = '无法确认宿主任务状态，未发送快捷键。'
        if scheduled:
            if phase_of(snap) != 'running' or snap.runtime.phase != 'running' or not snap.runtime.start or not snap.host_born:
                return uncertain, None
            return '', (snap.host_pids[0], scheduled.action, snap.runtime.start, cfg.ui.remote_stop_hotkey,
                        0, snap.runtime.start, snap.runtime.ids, getattr(snap, 'host_born', 0))
        if any(h.key == 'events' and not h.ok for h in self.hub.health()):
            return uncertain, None
        task = snap.current
        if task is None:
            if phase_of(snap) != 'idle':
                return uncertain, None
            return '当前没有正在运行的任务，无需停止。', None
        if phase_of(snap) != 'running' or not task.action or not task.started_at:
            return uncertain, None
        return '', (snap.host_pids[0], task.action, task.started_at, cfg.ui.remote_stop_hotkey,
                    task.pid, snap.runtime.start, snap.runtime.ids, getattr(snap, 'host_born', 0))

    async def _stop(self, conv_id: str, routed: Route, local: bool = False) -> Reply:
        from .router import ALIASES
        if not local and self.config().ui.remote_stop_enabled is not True:
            return Reply(STOP_DEGRADE, intent='stop', confidence=routed.confidence)
        # 普通询问也可能命中关键词打分，只有完整别名可以操作宿主。
        command = ''.join(routed.raw.split()).replace('／', '/').removeprefix('/')
        if not local and command not in ALIASES['stop']:
            return Reply('请单独发送 /停止，未发送快捷键。')
        if self._stop_lock.locked():
            return Reply('已有停止请求正在处理，未重复发送。')
        async with self._stop_lock:
            return await self._execute_stop(conv_id, local)

    async def _execute_stop(self, conv_id, local=False, plan=None):
        if self._last_stop_at is not None and time.monotonic() - self._last_stop_at < 8:
            return Reply('停止请求冷却中，请等待 8 秒后再试，未重复发送。')
        error, target = self._stop_gate(conv_id, local=local, scheduled=plan)
        if error:
            return Reply(error)
        if plan and scheduled_identity(target) != plan.target:
            return Reply('原宿主、自动流或快捷键已变化，未发送快捷键。')
        await asyncio.sleep(0.3)
        error, fresh = self._stop_gate(conv_id, local=local, scheduled=plan)
        if error or fresh != target:
            return Reply(error or '宿主、任务或快捷键发生变化，已取消停止。')
        if plan and not 0 <= util.now_local().timestamp() - plan.due <= 60:
            return Reply('已超出执行时间，未发送快捷键。')
        self._last_stop_at = time.monotonic()
        try:
            await asyncio.to_thread(send_start_hotkey, target[3])
        except (HotkeyError, OSError):
            return Reply('未确认快捷键发送成功，未自动重试。请检查快捷键与权限。')
        for _ in range(10):
            await asyncio.sleep(0.5)
            snap = self.state.snapshot(max_age=0)
            if (not snap.host_alive or tuple(snap.host_pids) != (target[0],)
                    or getattr(snap, 'host_born', 0) != target[7]):
                break
            if phase_of(snap) == 'idle' and snap.runtime.finish >= target[5]:
                if self.schedule.pending:
                    self.schedule.save()
                return Reply('已确认宿主任务已停止。')
        return Reply('停止快捷键已发送一次，暂未确认任务停止。请检查宿主全局快捷键、当前自动流及权限，机器人不会自动重发。')

    # ---------------------------------------------------------- 记录上下文
    def _reply(self, conv_id: str, reply: Reply, route_text: str = "") -> Reply:
        self.contexts.remember(
            conv_id,
            Turn(
                intent=reply.intent,
                text=reply.text,
                full_text=reply.full_text or reply.text,
                at=time.monotonic(),
                route_text=route_text,
            ),
        )
        return reply

    # ---------------------------------------------------------- 测试台（FR-5）
    def preview(self, text: str) -> dict[str, object]:
        routed = route(text)
        if routed.intent == "help" and routed.confidence == 0.0:
            return {
                "route": routed.as_dict(),
                "reply": cards.NOT_UNDERSTOOD,
                "images": 0,
                "hit": False,
            }
        if routed.intent.startswith('harvest_'):
            return {'route': routed.as_dict(), 'reply': f'（图片指令：实际仅返回{routed.matched}总账长图）', 'images': 1, 'hit': True}
        try:
            snap = self.state.snapshot()
            if routed.intent == "status":
                reply_text = cards.status_card(snap)
            elif routed.intent == "log":
                host = self.hostcfg.load()
                reply_text = cards.log_card(self.events.recent(int(routed.arg or 10)), 10, host.labels if host else None)
            elif routed.intent == "stats":
                reply_text = cards.stats_card(snap.stats, snap)
            elif routed.intent == "fishing_daily":
                day = self.history.fishing_day()
                prev = self.history.fishing_day(day.day - __import__("datetime").timedelta(days=1))
                reply_text = cards.daily_fishing_text(day, prev if prev.sessions else None)
            elif routed.intent == "fishing_round":
                reply_text = cards.round_text(self.state.round_stats())
            elif routed.intent == "tasks":
                reply_text = cards.tasks_card(snap)
            elif routed.intent == "report":
                days = 7 if routed.arg == "weekly" else 1
                reply_text = cards.report_card(self.history.report(days), "周报" if days == 7 else "日报")
            elif routed.intent == "stop":
                ui = self.config().ui
                reply_text = ('停止快捷键已关闭。' if not ui.stop_hotkey_enabled else
                              f'测试台预览：停止快捷键 {ui.remote_stop_hotkey}，未执行。' if ui.remote_stop_enabled else STOP_DEGRADE)
            elif routed.intent == "screenshot":
                reply_text = "（测试台不真抓帧，实际会返回当前画面 JPEG；失败时回退失败现场图）"
            elif routed.intent == "help":
                reply_text = cards.HELP_TEXT
            else:
                reply_text = NO_CONTEXT
            return {"route": routed.as_dict(), "reply": reply_text, "images": 0, "hit": True}
        except Exception as exc:
            return {"route": routed.as_dict(), "reply": f"预览失败：{exc}", "images": 0, "hit": False}
