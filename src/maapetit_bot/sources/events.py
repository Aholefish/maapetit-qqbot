"""D1 数据源：``debug/messages/YYYYMMDD-<pid>.log``（JSONL 事件流）。

这是插件的主数据源。实现要点：
- 增量 tail：按偏移量读取，新文件自动发现，截断自动回退；
- 内存环形缓冲 500 条（PRD Q7），不落盘副本；
- 心跳与重复噪声折叠，避免把 ``MaaPetit ready`` 刷屏；
- 会话（Session）从"开始…"到"…已停止"自动配对，并解析渔获汇总。
"""

from __future__ import annotations

import json
import re
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

from .. import util
from .base import SourceHub

RING_SIZE = 500
HEARTBEAT_TEXT = "MaaPetit ready"

# ---------------------------------------------------------------- 模型


@dataclass
class Event:
    at: datetime
    pid: int
    action: str
    message: str
    display: str | None = None
    severity: str = "info"  # info | warn | critical
    kind: str = "progress"  # session_start | session_end | failure | heartbeat | progress
    source_file: str = ""
    seq: int = 0

    @property
    def time_text(self) -> str:
        return self.at.strftime("%H:%M:%S")

    def short(self, limit: int = 90) -> str:
        if self.kind == 'radiant' and not self.action:
            return '已发现一条实际焕彩渔获'
        text = re.sub(r"\s+", " ", self.display or self.message).strip()
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def as_dict(self) -> dict[str, object]:
        return {
            "time": self.at.strftime("%Y-%m-%d %H:%M:%S"),
            "pid": self.pid,
            "action": self.action,
            "message": self.message,
            "severity": self.severity,
            "kind": self.kind,
        }


@dataclass
class FishCatch:
    name: str
    count: int
    rarity: str = ""  # gold | purple | ""
    radiant: int = 0  # 本次汇总结算里判定的焕彩个体数


@dataclass
class SessionRecord:
    action: str
    started_at: datetime | None
    ended_at: datetime
    casts: int = 0
    retracts: int = 0
    catches: int = 0
    eats: int = 0
    footprints: int = 0
    gold: int = 0
    purple: int = 0
    fish: list[FishCatch] = field(default_factory=list)
    summary: str = ""
    abnormal: bool = False
    reason: str = ""
    unidentified: int = 0

    @property
    def duration(self) -> timedelta:
        if not self.started_at:
            return timedelta(0)
        return max(timedelta(0), self.ended_at - self.started_at)


@dataclass
class SessionState:
    """当前正在跑的任务（由事件流推断）。"""

    action: str
    started_at: datetime
    last_event_at: datetime
    last_message: str = ""
    casts: int = 0
    catches: int = 0
    gold: int = 0
    purple: int = 0
    cooking_rounds: int = 0
    radiant: int = 0
    radiant_fish: dict[str, int] = field(default_factory=dict)
    pending_stop_at: datetime | None = None
    pending_stop_reason: str = ""
    pid: int = 0

    @property
    def category(self) -> str:
        return task_category(self.action)


# ---------------------------------------------------------------- 分类

# 这些不是自然语言关键词，而是宿主 D1 的固定证据。普通进度里的“超时”、
# “重试”、“无法确认”、“不可用”等不能改变任务生命周期。
_FAILURE_PREFIXES = ("失败现场：", "失败现场:")
_FAILURE_ACTION_TEXT = "动作返回失败"
_FAILURE_MESSAGES = {"无法连接游戏窗口"}
_STOPPING_MESSAGES = {
    "MaaPetit_CoastalFishing": {"已偏离海岸较远且周围未重新发现海面，海岸巡逻安全停止，避免在障碍物处卡住。"},
    "MaaPetit_InlandLakeFishing": {"鱼塘自动钓鱼停止。"},
    "MaaPetit_TreeChopping": {"自动砍树已停止。"},
}
_WARN_MARKERS = ("超时", "失败", "异常", "错误", "重试")
_HEARTBEAT_ACTIONS = {"MaaPetit_Daily_Message"}
_FISHING_ACTIONS = {
    "MaaPetit_CoastalFishing", "MaaPetit_Fishing", "MaaPetit_FishingSpot",
    "MaaPetit_BazaarFishing", "MaaPetit_BazaarBridgeFishing",
    "MaaPetit_FishingBazaarBridge", "MaaPetit_InlandLakeFishing",
}
_TREE_ACTIONS = {"MaaPetit_TreeChopping", "MaaPetit_TreeChoppingLineRoute", "MaaPetit_TreeChoppingLowAngle"}
# 由宿主 action 源码生成的启动模板（括号内参数随配置变化）。
_START_TEMPLATES = {
    "MaaPetit_CoastalFishing": re.compile(r"^开始海岸巡逻自动钓鱼（.+）……$"),
    "MaaPetit_InlandLakeFishing": re.compile(r"^鱼塘自动钓鱼已启动（.+）。$"),
    "MaaPetit_BazaarFishing": re.compile(r"^开始星空街市绕桥自动钓鱼（.+）……$"),
    "MaaPetit_BazaarBridgeFishing": re.compile(r"^开始星空街市绕桥自动钓鱼（.+）……$"),
    "MaaPetit_FishingBazaarBridge": re.compile(r"^开始星空街市绕桥自动钓鱼（.+）……$"),
    "MaaPetit_AutoCook": re.compile(r"^自动做菜已启动（.+）。$"),
    "MaaPetit_TreeChopping": re.compile(r"^自动砍树已启动（.+）。$"),
    "MaaPetit_TreeChoppingLineRoute": re.compile(r"^自动砍树已启动（.+）。$"),
    "MaaPetit_TreeChoppingLowAngle": re.compile(r"^低俯角倒走砍树已启动（.+）。$"),
}
# 固定汇总前缀。只要前缀和宿主的统计字段同时存在，才关闭会话。
_FISHING_END_RE = re.compile(
    r"^(?:海岸巡逻自动钓鱼(?:已停止|结束)|鱼塘自动钓鱼已停止|星空街市绕桥钓鱼(?:已停止|结束))"
    r"[：:].*(?:共抛竿\s*\d+\s*次|成功钓获\s*\d+\s*条).*。$"
)
_COOK_END_RE = re.compile('|'.join((
    r'已完成设定的 \d+ 轮自动做菜，任务安全结束。',
    r'自动做菜已手动停止（共完成 \d+ 轮）。',
    r'「开始烹饪」按钮当前不可用（材料已耗尽或未满足配方，共完成 \d+ 轮），自动做菜安全停止。',
    r'点击「开始烹饪」后未进入烹饪（可能背包已满或配方不可制作，已完成 \d+ 轮），自动做菜安全停止。',
    r'(?:烹饪界面已关闭或离开|「开始烹饪」按钮变为不可用|调整数量后烹饪按钮不可用或界面关闭|'
    r'确认帧检测到烹饪按钮不可用或界面关闭|等待本轮烹饪结算超时|等待进入烹饪超时)（已完成 \d+ 轮），自动做菜安全停止。',
    r'背包已满，请先清理背包。自动做菜已停止（已完成 \d+ 轮，本轮未计入）。',
)))
_TREE_END_RE = re.compile('|'.join((
    r'自动砍树已(?:手动)?停止（共完成 \d+ 处砍树点）。',
    r'检测到「联机生机值已耗尽」提示，自动砍树安全停止（共完成 \d+ 处(?:砍树点)?）。',
    r'(?:已沿(?:地砖|白线)走到路线终点|已倒走至白线路线终点)，自动砍树完成（共完成 \d+ 处砍树点）。',
    r'已达到设定(?:砍树上限|的砍树数量)（\d+ 处），自动砍树完成。',
    r'(?:体力不足且没有可吃的食物|检测到「联机生机值已耗尽」提示)，自动砍树停止（共 \d+ 处）。',
)))
_FAILURE_REASON = re.compile(r"已停止[：:](?P<reason>[^。；]*)")
# 仅用于汇总解析，不参与事件分类。
_ABNORMAL_MARKERS = _FAILURE_PREFIXES + (_FAILURE_ACTION_TEXT,)
_COOK_ROUND_RE = re.compile(r"已完成第\s*(\d+)\s*轮烹饪")

_CAST_RE = re.compile(r"共抛竿\s*(\d+)\s*次")
_RETRACT_RE = re.compile(r"完成收竿\s*(\d+)\s*次")
_EAT_RE = re.compile(r"自动进食\s*(\d+)\s*次")
_FOOT_RE = re.compile(r"顺手领足迹\s*(\d+)\s*项")
_FISH_RE = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9·]+?)(?:\[(金|紫|炫彩|焕彩)\])?\s*[×x]\s*(\d+)"
)
_FISH_SECTION = re.compile(r"渔获统计[：:](.+)$")
_ROUNDS_RE = re.compile(r"已完成\s*(\d+)\s*轮")
_UNIDENTIFIED_RE = re.compile(r"未识别名称(?:\s*)[×x]\s*(\d+)")
# 「第 247 竿触发新图鉴/渔获气泡「赤魟」【焕彩】（红线控线 4 次）。」
_RADIANT_CATCH_RE = re.compile(r"渔获气泡[「『](?P<name>[^」』]+)[」』]\s*[【\[]\s*焕彩\s*[】\]]")
_RADIANT_ALT_RE = re.compile(r"[「『](?P<name>[^」』]+)[」』]\s*[【\[]\s*焕彩\s*[】\]]")
_CAST_NO_RE = re.compile(r"第\s*(\d+)\s*竿")


def classify(action: str, message: str) -> tuple[str, str]:
    """按宿主固定 D1 模板分类；无法证明生命周期时一律保留为 progress。"""
    text = (message or "").strip()
    if action in _HEARTBEAT_ACTIONS and text == HEARTBEAT_TEXT:
        return "info", "heartbeat"
    if text.startswith(_FAILURE_PREFIXES) or text in _FAILURE_MESSAGES or text == _FAILURE_ACTION_TEXT:
        return "critical", "failure"
    # 失败证据必须是宿主完整固定消息；普通进度中附带的词不能升级。
    # 例如“镜头位移无法确认……动作返回失败”仍包含宿主失败动作证据，
    # 因此保留对固定失败短语的精确识别。
    if _FAILURE_ACTION_TEXT in text and text.endswith(_FAILURE_ACTION_TEXT):
        return "critical", "failure"

    start_re = _START_TEMPLATES.get(action)
    if start_re and start_re.fullmatch(text):
        return "info", "session_start"
    if action in _FISHING_ACTIONS and _FISHING_END_RE.fullmatch(text):
        return "info", "session_end"
    if action == "MaaPetit_AutoCook" and _COOK_END_RE.fullmatch(text):
        return "info", "session_end"
    if action in _TREE_ACTIONS and _TREE_END_RE.fullmatch(text):
        return "info", "session_end"
    if text in _STOPPING_MESSAGES.get(action, set()):
        return "info", "stopping"

    # 宿主没有可靠的固定 D1 暂停/恢复模板；这两个事件由 runtime.py 的
    # client-main.log 状态转换产生，不能从普通消息关键词猜测。
    if parse_radiant_catch(text)[0]:
        return "info", "radiant"
    if any(marker in text for marker in _WARN_MARKERS):
        return "warn", "progress"
    return "info", "progress"


def radiant_filename(message: str) -> str:
    match = re.search(r'已保存焕彩截图[：:]\s*([^/\\:*?"<>|\r\n]+\.png)\s*$', message, re.I)
    return match[1] if match and '..' not in match[1] else ''


def parse_radiant_catch(message: str) -> tuple[str, int | None]:
    """从单条事件里识别「钓到焕彩个体」。返回 (鱼名, 竿次)。

    宿主在起竿瞬间会写一条：第 247 竿触发新图鉴/渔获气泡「赤魟」【焕彩】（红线控线 4 次）。
    """
    text = message or ""
    match = _RADIANT_CATCH_RE.search(text) or _RADIANT_ALT_RE.search(text)
    if not match:
        return "", None
    name = match.group("name").strip()
    if not name:
        return "", None
    cast = _CAST_NO_RE.search(text)
    return name, int(cast.group(1)) if cast else None


def parse_fish(summary: str) -> tuple[list[FishCatch], int, int]:
    """从汇总句里解析渔获列表（含稀有度）与金/紫计数。"""
    match = _FISH_SECTION.search(summary)
    if not match:
        return [], 0, 0
    body = match.group(1)
    fish: list[FishCatch] = []
    gold = purple = 0
    for name, rarity_mark, count_text in _FISH_RE.findall(body):
        name = name.strip("、，,。 ；")
        if not name or name.startswith("未识别名称"):
            continue
        count = int(count_text)
        mark = rarity_mark or ""
        rarity = {"金": "gold", "紫": "purple"}.get(mark, "")
        radiant = count if mark in ("炫彩", "焕彩") else 0
        if rarity == "gold":
            gold += count
        elif rarity == "purple":
            purple += count
        fish.append(FishCatch(name=name, count=count, rarity=rarity, radiant=radiant))
    return fish, gold, purple


def parse_session_summary(action: str, message: str, ended_at: datetime, started_at: datetime | None) -> SessionRecord:
    casts = int(m.group(1)) if (m := _CAST_RE.search(message)) else 0
    retracts = int(m.group(1)) if (m := _RETRACT_RE.search(message)) else 0
    eats = int(m.group(1)) if (m := _EAT_RE.search(message)) else 0
    foot = int(m.group(1)) if (m := _FOOT_RE.search(message)) else 0
    fish, gold, purple = parse_fish(message)
    unidentified = int(m.group(1)) if (m := _UNIDENTIFIED_RE.search(message)) else 0
    fish_total = sum(f.count for f in fish)
    # 渔获统计里会把「未识别名称 ×N」单独列出；宿主的总收竿数含空竿/失败，
    # 因此以鱼种明细 + 未识别为准，明细缺失时才退回收竿数
    catches = fish_total + unidentified if fish_total else retracts
    abnormal = any(marker in message for marker in _ABNORMAL_MARKERS)
    reason = ""
    if abnormal:
        reason_match = _FAILURE_REASON.search(message)
        if reason_match:
            reason = reason_match.group("reason").strip()
        else:
            rounds = _ROUNDS_RE.search(message)
            reason = message[:120]
            if rounds:
                reason = f"{reason}（{rounds.group(0)}）"
    return SessionRecord(
        action=action,
        started_at=started_at,
        ended_at=ended_at,
        casts=casts,
        retracts=retracts,
        eats=eats,
        footprints=foot,
        catches=catches,
        gold=gold,
        purple=purple,
        fish=fish,
        summary=message,
        abnormal=abnormal,
        reason=reason,
        unidentified=unidentified,
    )


# ---------------------------------------------------------------- 文件 tail


@dataclass
class _Cursor:
    offset: int = 0
    partial: str = ""
    inode: int = 0


class EventStream:
    """轮询 D1 目录，产出增量事件与内存环形缓冲。"""

    def __init__(self, hub: SourceHub, ring_size: int = RING_SIZE) -> None:
        self.hub = hub
        self.ring: deque[Event] = deque(maxlen=ring_size)
        self.sessions: list[SessionRecord] = []
        self.current: SessionState | None = None
        self._cursors: dict[str, _Cursor] = {}
        self._seq = 0
        self._listeners: list[Callable[[list[Event]], None]] = []
        self.dropped = 0
        self.today_events = 0
        self._today = datetime.now().date()
        self._last_poll = 0.0
        self._seeded = False

    # -- 目录
    @property
    def messages_dir(self) -> Path:
        return self.hub.path("debug", "messages")

    def _files(self) -> list[Path]:
        try:
            files = [p for p in self.messages_dir.glob("*.log") if p.is_file()]
        except OSError:
            return []
        return sorted(files, key=lambda p: p.stat().st_mtime)

    # -- 监听
    def add_listener(self, fn: Callable[[list[Event]], None]) -> None:
        self._listeners.append(fn)

    def _emit(self, events: list[Event]) -> None:
        for fn in list(self._listeners):
            try:
                fn(events)
            except Exception:
                continue

    # -- 初始播种：读取各文件尾部，取最近 500 条用于"最近事件"与状态推断
    def seed(self, max_bytes_per_file: int = 256 * 1024) -> int:
        files = self._files()
        if not files:
            self.hub.set_health(
                "events", "事件流 (D1)", False, "未找到 debug/messages/*.log", str(self.messages_dir)
            )
            return 0
        batch: list[Event] = []
        for path in files:
            try:
                size = path.stat().st_size
            except OSError:
                continue
            cursor = _Cursor(offset=size)
            # 读取尾部窗口用于播种，随后从文件末尾继续增量
            start = max(0, size - max_bytes_per_file)
            cursor.offset = start
            cursor.partial = ""
            lines, new_offset, partial = _read_lines(path, cursor, allow_partial_start=(start > 0))
            cursor.offset = new_offset
            cursor.partial = partial
            self._cursors[path.name] = cursor
            batch.extend(self._parse_lines(lines, path.name))
        batch.sort(key=lambda e: e.at)
        for event in batch[-RING_SIZE:]:
            self._ingest(event, notify=False)
        self._seeded = True
        self.hub.set_health(
            "events",
            "事件流 (D1)",
            True,
            f"{len(files)} 个日志文件，缓冲 {len(self.ring)} 条",
            str(self.messages_dir),
        )
        return len(batch)

    # -- 增量轮询
    def poll(self) -> list[Event]:
        if not self._seeded:
            self.seed()
            return []
        new_events: list[Event] = []
        files = self._files()
        if not files:
            self.hub.set_health("events", "事件流 (D1)", False, "日志目录为空", str(self.messages_dir))
            return []
        for path in files:
            cursor = self._cursors.get(path.name)
            if cursor is None:
                cursor = _Cursor(offset=0)
                self._cursors[path.name] = cursor
            try:
                if path.stat().st_size < cursor.offset:
                    cursor.offset = 0
                    cursor.partial = ""
            except OSError:
                continue
            try:
                lines, new_offset, partial = _read_lines(path, cursor)
            except OSError:
                continue
            cursor.offset = new_offset
            cursor.partial = partial
            if lines:
                parsed = self._parse_lines(lines, path.name)
                parsed.sort(key=lambda e: e.at)
                new_events.extend(parsed)
        if new_events:
            new_events.sort(key=lambda e: e.at)
            for event in new_events:
                self._ingest(event, notify=False)
            self._emit(new_events)
        self._update_health(files)
        try:
            self._today_check()
        except Exception:
            pass
        return new_events

    # -- 解析
    def _parse_lines(self, lines: Iterable[str], source: str) -> list[Event]:
        out: list[Event] = []
        for line in lines:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(raw, dict):
                continue
            at = _parse_time(raw.get("timestamp"))
            if at is None:
                continue
            action = str(raw.get("action") or "")
            message = str(raw.get("message") or "")
            display = raw.get("display")
            severity, kind = classify(action, message)
            self._seq += 1
            out.append(
                Event(
                    at=at,
                    pid=int(raw.get("pid") or 0),
                    action=action,
                    message=message,
                    display=str(display) if display is not None else None,
                    severity=severity,
                    kind=kind,
                    source_file=source,
                    seq=self._seq,
                )
            )
        return out

    def _ingest(self, event: Event, notify: bool = True) -> None:
        if event.kind == "heartbeat":
            # 心跳不进可见缓冲，也不刷新任务"最后活动时间"：
            # 否则 FR-4.4「长时间无进展」永远不会触发
            self.dropped += 1
            return
        # 连续完全相同的进度消息折叠（如"检测到鱼线仍处于抛出状态"）
        if (self.ring and event.kind == 'progress' and self.ring[-1].pid == event.pid
                and self.ring[-1].action == event.action and self.ring[-1].message == event.message):
            self.dropped += 1
            last = self.ring[-1]
            last.at = event.at
            if self.current and event.action == self.current.action and event.pid == self.current.pid:
                self.current.last_event_at = max(self.current.last_event_at, event.at)
            return
        self.ring.append(event)
        if event.at.date() == self._today:
            self.today_events += 1
        self._update_session(event)
        if notify:
            self._emit([event])

    def _update_session(self, event: Event) -> None:
        if task_category(event.action) == 'assist':
            return
        if event.kind == "session_start":
            if (self.current and self.current.action == event.action
                    and self.current.pid == event.pid and not self.current.pending_stop_at
                    and 0 <= (event.at - self.current.started_at).total_seconds() <= 30):
                self.current.last_event_at = event.at
                self.current.last_message = event.message
                return
            self.current = SessionState(
                action=event.action, pid=event.pid,
                started_at=event.at, last_event_at=event.at, last_message=event.message,
            )
            return
        if self.current is None:
            return
        if event.action != self.current.action:
            return
        if self.current.pid == 0:
            # A ledger-recovered session has no D1 PID until the first live
            # event arrives. Bind it once, then keep normal PID isolation.
            self.current.pid = event.pid
        elif event.pid != self.current.pid:
            return
        self.current.last_event_at = event.at
        self.current.last_message = event.message
        if event.kind == "radiant":
            # 每次真的钓到焕彩个体宿主都会写一条「渔获气泡「赤魟」【焕彩】」，
            # 用它累计本轮焕彩数，而不是按鱼名猜
            name, _cast = parse_radiant_catch(event.message)
            if name:
                self.current.radiant += 1
                self.current.radiant_fish[name] = self.current.radiant_fish.get(name, 0) + 1
            return
        if event.kind == "stopping":
            # "安全停止" 之类只是收尾前兆，等带统计的汇总句到了再关闭会话
            self.current.pending_stop_at = event.at
            self.current.pending_stop_reason = event.message
            return
        round_match = _COOK_ROUND_RE.search(event.message)
        if round_match:
            self.current.cooking_rounds = max(
                self.current.cooking_rounds, int(round_match.group(1))
            )
        # A diagnostic is not proof that the host has stopped.
        if event.kind == 'session_end' and event.severity != 'critical':
            record = parse_session_summary(
                event.action, event.message, event.at, self.current.started_at
            )
            if not record.reason and self.current.pending_stop_reason:
                record.reason = self.current.pending_stop_reason[:120]
            self.sessions.append(record)
            if event.kind == "session_end" or record.abnormal:
                self.current = None

    # -- 查询
    def recent(self, count: int = 10, include_heartbeat: bool = False) -> list[Event]:
        events = [e for e in self.ring if include_heartbeat or e.kind != "heartbeat"]
        return list(reversed(events[-count:])) if count > 0 else []

    def last_event_at(self) -> datetime | None:
        return self.ring[-1].at if self.ring else None

    def last_event(self) -> Event | None:
        return self.ring[-1] if self.ring else None

    def events_between(self, start: datetime, end: datetime) -> list[Event]:
        return [e for e in self.ring if start <= e.at <= end]

    def find_abnormal(self, limit: int = 20) -> list[Event]:
        return [e for e in self.ring if e.severity in ("warn", "critical")][-limit:]

    # -- 健康
    def _update_health(self, files: list[Path]) -> None:
        newest = files[-1]
        age = datetime.now().timestamp() - newest.stat().st_mtime if files else 0
        ok = newest.suffix == ".log"
        detail = f"{len(files)} 个文件；最新 {newest.name}（{int(age)}s 前更新）"
        self.hub.set_health("events", "事件流 (D1)", ok, detail, str(self.messages_dir))

    def _today_check(self) -> None:
        if datetime.now().date() != self._today:
            self._today = datetime.now().date()
            self.today_events = 0

    # -- 控制台日志浏览器用
    def filtered(
        self,
        keyword: str = "",
        action: str = "",
        severity: str = "",
        limit: int = 200,
    ) -> list[Event]:
        items = [e for e in self.ring if e.kind != "heartbeat"]
        if action:
            items = [e for e in items if e.action == action]
        if severity:
            items = [e for e in items if e.severity == severity]
        if keyword:
            needle = keyword.lower()
            items = [e for e in items if needle in (e.message or "").lower()]
        return list(reversed(items[-limit:]))

    def action_counts(self) -> Counter[str]:
        return Counter(e.action for e in self.ring if e.kind != "heartbeat")


def _read_lines(
    path: Path,
    cursor: _Cursor,
    allow_partial_start: bool = False,
) -> tuple[list[str], int, str]:
    """按偏移量读取完整行，返回 ``(lines, new_offset, partial)``。"""
    with path.open("rb") as fh:
        fh.seek(cursor.offset)
        chunk = fh.read()
        new_offset = cursor.offset + len(chunk)
    try:
        text = chunk.decode("utf-8", "replace")
    except Exception:
        text = chunk.decode("latin-1", "replace")
    if allow_partial_start:
        # 从文件中部开始时丢掉第一个不完整的行
        nl = text.find("\n")
        if nl >= 0:
            text = text[nl + 1 :]
        else:
            text = ""
    text = cursor.partial + text
    lines = text.split("\n")
    partial = lines.pop() if lines else ""
    return lines, new_offset, partial


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    normalized = value.replace("Z", "+00:00")
    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(normalized[: len(fmt) + 3], fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt


def scan_history(messages_dir: Path, since: datetime, now: datetime | None = None) -> list[SessionRecord]:
    """扫描 D1 历史文件，重建会话记录（用于日报/周报）。"""
    if since.tzinfo is None:
        since = since.astimezone()
    now = now or datetime.now().astimezone()
    records: list[SessionRecord] = []
    try:
        files = sorted(messages_dir.glob("*.log"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return []
    open_sessions: dict[str, datetime] = {}
    pending_stops: dict[str, str] = {}
    for path in files:
        try:
            if path.stat().st_mtime < since.timestamp() - 6 * 3600:
                continue
        except OSError:
            continue
        try:
            fh = path.open("r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue
                at = _parse_time(raw.get("timestamp"))
                if at is None or at < since:
                    continue
                action = str(raw.get("action") or "")
                message = str(raw.get("message") or "")
                severity, kind = classify(action, message)
                if kind == "heartbeat":
                    continue
                if kind == "stopping":
                    pending_stops[action] = message
                    continue
                if kind == "session_start":
                    open_sessions[action] = at
                    pending_stops.pop(action, None)
                elif kind == 'session_end':
                    started = open_sessions.pop(action, None)
                    record = parse_session_summary(action, message, at, started)
                    if not record.reason and action in pending_stops:
                        record.reason = pending_stops.pop(action)[:120]
                    records.append(record)
    records.sort(key=lambda r: r.ended_at)
    return records


def scan_radiant_by_day(
    messages_dir: Path, since: datetime, until: datetime, max_files: int = 80
) -> dict[date, dict[str, int]]:
    """按统计日汇总「渔获气泡【焕彩】」的鱼种次数。

    宿主的会话汇总句只用 ``[金]/[紫]`` 标品质，**不写焕彩**；
    真正能证明"这条是焕彩"的只有起竿瞬间的「渔获气泡「赤魟」【焕彩】」事件。
    所以今日/本轮的焕彩只能按这些事件累计，不能按鱼名从累计数据里猜。
    """
    by_day: dict[date, dict[str, int]] = {}
    try:
        files = sorted(messages_dir.glob("*.log"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return by_day
    cutoff = (since - timedelta(days=1)).timestamp()
    for path in files[-max_files:]:
        try:
            if path.stat().st_mtime < cutoff:
                continue
            fh = path.open("r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if "焕彩" not in line:
                    continue
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue
                at = _parse_time(raw.get("timestamp"))
                if at is None or at < since or at >= until:
                    continue
                name, _cast = parse_radiant_catch(str(raw.get("message") or ""))
                if not name:
                    continue
                day = (at - timedelta(hours=util.DAY_CUTOFF_HOUR)).date()
                bucket = by_day.setdefault(day, {})
                bucket[name] = bucket.get(name, 0) + 1
    return by_day


# ---------------------------------------------------------------- 中文动作名

ACTION_LABELS = {
    "MaaPetit_CoastalFishing": "海岸巡逻自动钓鱼",
    "MaaPetit_Fishing": "定点自动钓鱼",
    "MaaPetit_FishingSpot": "定点自动钓鱼",
    "MaaPetit_BazaarFishing": "星空街市绕桥自动钓鱼",
    "MaaPetit_BazaarBridgeFishing": "星空街市绕桥自动钓鱼",
    "MaaPetit_InlandLakeFishing": "鱼塘自动钓鱼",
    "MaaPetit_Assist_Fishing": "常驻辅助钓鱼",
    "MaaPetit_FishingBazaarBridge": "星空街市绕桥自动钓鱼",
    "MaaPetit_AutoCook": "自动做菜",
    "MaaPetit_Exploration": "常驻辅助",
    "MaaPetit_CloseGame": "关闭游戏",
    "MaaPetit_StartGame": "启动游戏",
    "MaaPetit_Daily_Message": "日常消息",
}

CATEGORY_LABELS = {
    "fishing": "钓鱼",
    "cooking": "做菜",
    "assist": "常驻辅助",
    "system": "游戏控制",
    "other": "任务",
}


def task_category(action: str) -> str:
    """把宿主动作名归到 钓鱼 / 做菜 / 常驻辅助 / 游戏控制 / 其它。"""
    if action in {"MaaPetit_CoastalFishing", "MaaPetit_Fishing", "MaaPetit_FishingSpot",
                  "MaaPetit_BazaarFishing", "MaaPetit_FishingBazaarBridge",
                  "MaaPetit_BazaarBridgeFishing", "MaaPetit_InlandLakeFishing"}:
        return "fishing"
    if action == "MaaPetit_AutoCook":
        return "cooking"
    if action == "MaaPetit_Exploration" or (action or "").startswith("MaaPetit_Assist_"):
        return "assist"
    if action in {"MaaPetit_CloseGame", "MaaPetit_StartGame"}:
        return "system"
    return "other"


def action_label(action: str, task_labels: dict[str, str] | None = None) -> str:
    if task_labels:
        key = action.replace("MaaPetit_", "")
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()
        for candidate in (key, snake, key.lower()):
            if candidate in task_labels:
                return task_labels[candidate]
    return ACTION_LABELS.get(action, action or "未知任务")
