"""D3 账本数据源：直接读宿主已整合的渔获统计（与 MXU 统计面板同源）。

宿主在 ``config/fishing_stats/<区域>/<账号>.json`` 里已经把「日 / 轮 / 鱼种 / 品质 /
焕彩 / 分小时」全部算好，插件不再从人类可读日志里二次推导，避免口径冲突。

关键事实（宿主 0.2.6-beta.2，源码只读核对）：
- 游戏日按 **06:00** 分区（``fishing_stats.py`` 注释 / ``daily.clock.DAILY_RESET_HOUR``）；
- ``MAX_DAYS=400``、``MAX_SESSIONS_PER_DAY=200``；
- 写入是原子发布（tmp + fsync + ``os.replace``），读取不会遇到半截 JSON；
- 每条鱼后 ``flush(force=True)``，所以「本轮」近似实时。
"""

from __future__ import annotations

import json
import threading
import re


def _issue(data, prefix=""):
    required = ("casts", "catches", "gold_rarity_catches", "purple_catches", "radiant_catches", "duration_secs")
    missing = [prefix + key for key in required if data.get(prefix + key) is None]
    return "账本部分字段未记录：" + ", ".join(missing) if missing else ""
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .base import SourceHub
from .stats import FishStat, FishingStats, RARITY_WEIGHT

# 1/2/3 星概率权重：与宿主默认一致（65 : 30 : 5）
DEFAULT_STAR_WEIGHTS = (0.65, 0.30, 0.05)

# 账本 mode → 宿主动作名（沿用现有标签体系）
MODE_ACTIONS = {
    "coastal": "MaaPetit_CoastalFishing",
    "spot": "MaaPetit_FishingSpot",
    "bazaar_bridge": "MaaPetit_BazaarBridgeFishing",
    "inland_lake": "MaaPetit_InlandLakeFishing",
}


def mode_action(mode: str) -> str:
    if mode == 'assist':
        return 'MaaPetit_Exploration'
    return MODE_ACTIONS.get(mode, '其他/未知模式')


QUALITY_RARITY = {3: "gold", 2: "purple", 0: "", 1: ""}


@dataclass
class LedgerFish:
    name: str
    count: int
    rarity: str = ""
    radiant: int = 0


@dataclass
class LedgerSession:
    session_id: str
    mode: str
    started_at: datetime | None
    ended_at: datetime | None
    duration_secs: float
    status: str
    stop_reason: str = ""
    casts: int = 0
    catches: int = 0
    gold: int = 0            # 金品质
    purple: int = 0
    issue: str = ""
    gold_border: int = 0     # 金边鱼影
    radiant: int = 0
    new_catches: int = 0
    unidentified: int = 0
    eats: int = 0
    escaped: int = 0
    timeouts: int = 0
    red_pauses: int = 0
    fish: list[LedgerFish] = field(default_factory=list)
    radiant_fish: dict[str, int] = field(default_factory=dict)
    hourly: dict[str, dict[str, int]] = field(default_factory=dict)
    last_catch: dict[str, object] | None = None
    meta: dict[str, object] = field(default_factory=dict)

    @property
    def running(self) -> bool:
        return self.status == "running"

    @property
    def action(self) -> str:
        # 仅供统计分类；自动轮次由 _rounds 的正式模式白名单筛选。
        return mode_action(self.mode)

    @property
    def minutes(self) -> float:
        return self.duration_secs / 60.0

    @property
    def hit_rate(self) -> float | None:
        return self.catches / self.casts * 100 if self.casts else None

    @property
    def per_hour(self) -> float:
        hours = self.duration_secs / 3600.0
        return self.catches / hours if hours > 0.05 else 0.0


@dataclass
class LedgerDay:
    day: date
    sessions_count: int = 0
    completed: int = 0
    casts: int = 0
    catches: int = 0
    gold: int = 0
    purple: int = 0
    issue: str = ""
    gold_border: int = 0
    radiant: int = 0
    new_catches: int = 0
    unidentified: int = 0
    eats: int = 0
    escaped: int = 0
    timeouts: int = 0
    duration_secs: float = 0.0
    fish: list[LedgerFish] = field(default_factory=list)
    sessions: list[LedgerSession] = field(default_factory=list)

    @property
    def minutes(self) -> float:
        return self.duration_secs / 60.0

    @property
    def hit_rate(self) -> float | None:
        return self.catches / self.casts * 100 if self.casts else None

    @property
    def per_hour(self) -> float:
        hours = self.duration_secs / 3600.0
        return self.catches / hours if hours > 0.05 else 0.0


@dataclass
class ProfitEstimate:
    """按宿主默认星级权重估算的生鱼直卖收益。"""

    total: int = 0
    per_hour: float = 0.0
    by_rarity: dict[str, int] = field(default_factory=lambda: {"gold": 0, "purple": 0, "": 0})
    counts: dict[str, int] = field(default_factory=lambda: {"gold": 0, "purple": 0, "": 0})
    priced: int = 0
    unpriced: int = 0
    weights: tuple[float, float, float] = DEFAULT_STAR_WEIGHTS
    table_version: str = ""

    @property
    def available(self) -> bool:
        return self.total > 0 or self.priced > 0


class PriceTable:
    """宿主材料/鱼价表：``resource/data/material_prices.json``。"""

    def __init__(self, hub: SourceHub) -> None:
        self.hub = hub
        self._cache: tuple[float, dict[str, tuple[int, tuple[int, ...]]], str] | None = None

    @property
    def path(self) -> Path:
        return self.hub.path("resource", "data", "material_prices.json")

    def load(self) -> tuple[dict[str, tuple[int, tuple[int, ...]]], str]:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return {}, ""
        if self._cache and self._cache[0] == mtime:
            return self._cache[1], self._cache[2]
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return {}, ""
        table: dict[str, tuple[int, tuple[int, ...]]] = {}
        version = str(raw.get("version") or "")
        for item in raw.get("items") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            prices = item.get("sellPrices") or []
            if not name or not isinstance(prices, list) or not prices:
                continue
            try:
                values = tuple(int(x) for x in prices[:3])
                quality = int(item.get("quality") or 0)
            except (TypeError, ValueError):
                continue
            if len(values) == 1:
                values = (values[0],) * 3
            elif len(values) == 2:
                values = (values[0], values[1], values[1])
            table[name] = (quality, values)
        self._cache = (mtime, table, version)
        return table, version


class LedgerSource:
    """读取当前账号账本；任何异常都返回 None 由上层降级。"""

    def __init__(self, hub: SourceHub) -> None:
        self.hub = hub
        self.prices = PriceTable(hub)
        self._cache: dict[Path, tuple[tuple[int, int, int], dict]] = {}
        self._selected: Path | None = None
        self._lock = threading.RLock()

    @property
    def stats_dir(self) -> Path:
        return self.hub.path("config", "fishing_stats")

    # ---------------------------------------------------------------- 文件
    def _read(self, path, scope):
        stat = path.stat()
        signature = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        cached = self._cache.get(path)
        if cached and cached[0] == signature:
            return cached[1]
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        expected = "default" if path.stem == "default" else f"CN:{path.stem}"
        if not isinstance(raw, dict) or raw.get("scope") != scope or raw.get("account_key") != expected:
            raise ValueError("账号或类型不匹配")
        if raw.get("schema_version") != 1:
            raise ValueError("不支持的 schema 版本")
        if not _time(raw.get("updated_at")):
            raise ValueError("更新时间无效")
        if scope == "fishing_stats":
            if not isinstance(raw.get("days"), dict) or not isinstance(raw.get("totals"), dict):
                raise ValueError("缺少日期或累计统计")
            for bucket in raw["days"].values():
                if not isinstance(bucket, dict) or not isinstance(bucket.get("summary"), dict) or not isinstance(bucket.get("sessions"), list):
                    raise ValueError("日期桶不完整")
        self._cache[path] = signature, raw
        return raw

    def doc(self) -> dict | None:
        with self._lock:
            root = self.stats_dir
            files = [p for p in (root / "CN").glob("*.json") if re.fullmatch(r"[0-9]{1,32}", p.stem)]
            if (root / "default.json").is_file():
                files.append(root / "default.json")
            if self._selected and self._selected.is_relative_to(root) and self._selected not in files:
                files.append(self._selected)
            keep = set(files)
            if self._selected and self._selected.name == 'default.json':
                keep.add(root.parent / 'harvest_stats' / 'default.json')
            elif self._selected and self._selected.parent.name == 'CN':
                keep.add(root.parent / 'harvest_stats' / 'CN' / self._selected.name)
            self._cache = {p: v for p, v in self._cache.items() if p in keep}
            valid, errors = {}, {}
            for path in files:
                try:
                    if path == self._selected and not path.is_file():
                        self._selected = None
                except OSError:
                    pass
                try:
                    raw = self._read(path, "fishing_stats")
                    valid[path] = _time(raw["updated_at"]).timestamp()
                except (OSError, ValueError, OverflowError) as exc:
                    errors[path] = str(exc) if type(exc) is ValueError else type(exc).__name__
            if not valid or self._selected in errors:
                path = self._selected if self._selected in errors else next(iter(errors), root)
                self.hub.set_health("ledger", "渔获账本 (D3)", False, errors.get(path, "未找到活动账本"), str(path))
                return None
            path = max(valid, key=lambda p: (valid[p], p == self._selected, str(p)))
            self._selected = path
            raw = self._cache[path][1]
            detail = f"{raw['account_key']} · {len(raw['days'])} 天 · schema 1 · {raw['updated_at']}"
            self.hub.set_health("ledger", "渔获账本 (D3)", True, detail, str(path))
            return raw

    def harvest_doc(self):
        """Select and read under one lock so an account switch cannot mix ledgers."""
        with self._lock:
            if self.doc() is None:
                return None
            path = self.hub.path('config', 'harvest_stats') / self._selected.relative_to(self.stats_dir)
            return self._read(path, 'harvest_stats')

    def harvest_status(self) -> str:
        with self._lock:
            if self.doc() is None:
                return "尚未确定活动账号"
            path = self.hub.path("config", "harvest_stats") / self._selected.relative_to(self.stats_dir)
            try:
                kinds = self._read(path, "harvest_stats")["kinds"]
                if not isinstance(kinds, dict):
                    raise ValueError('收获分类无效')
                values = []
                for key, label in (('shore', '赶海'), ('insect', '捕虫')):
                    count = kinds.get(key, {}).get('totals', {}).get('total_catches')
                    values.append(f"{label} {count if type(count) is int and count >= 0 else '未记录'}")
                return " · ".join(values)
            except FileNotFoundError:
                return "当前账号尚未生成独立收获账本"
            except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
                return f"收获账本不可用 · {type(exc).__name__}"

    # ---------------------------------------------------------------- 模型
    def stats(self, *, raw=None) -> FishingStats | None:
        if raw is None:
            raw = self.doc()
        if raw is None:
            return None
        totals = raw.get("totals") or {}
        fish = [
            FishStat(
                name=item.name,
                count=item.count,
                rarity=item.rarity,
                radiant=item.radiant,
            )
            for item in self._fish_list(totals.get("fish") or {}, rarity_map=None)
        ]
        stats = FishingStats(
            account=str(raw.get("account_key") or "default"),
            updated_at=_time(raw.get("updated_at")),
            active_days=int(totals.get("active_days") or 0),
            sessions=int(totals.get("total_sessions") or 0),
            completed_sessions=int(totals.get("completed_sessions") or 0),
            casts=int(totals.get("total_casts") or 0),
            catches=int(totals.get("total_catches") or 0),
            gold=int(totals.get("total_gold_rarity_catches") or 0),
            purple=int(totals.get("total_purple_catches") or 0),
            gold_border=int(totals.get("total_gold_catches") or 0),
            gold_rarity=int(totals.get("total_gold_rarity_catches") or 0),
            radiant=int(totals.get("total_radiant_catches") or 0),
            new_catches=int(totals.get("total_new_catches") or 0),
            unidentified=int(totals.get("total_unidentified_catches") or 0),
            eats=int(totals.get("total_eats") or 0),
            escaped=int(totals.get("total_escaped") or 0),
            timeouts=int(totals.get("total_timeouts") or 0),
            duration_secs=float(totals.get("total_duration_secs") or 0),
            best_per_hour=float(totals.get("best_catches_per_hour") or 0),
            first_recorded_at=_time(totals.get("first_recorded_at")),
            fish=fish,
        )
        stats.issue = _issue(totals, "total_")
        return stats

    def day(self, target: date, *, raw=None) -> LedgerDay | None:
        if raw is None:
            raw = self.doc()
        if raw is None:
            return None
        days = raw.get("days") or {}
        item = days.get(target.isoformat())
        if not isinstance(item, dict):
            return None
        summary = item.get("summary") or {}
        base = self._base_rarity(raw)
        sessions = [
            self._session(s, base) for s in item.get("sessions") or [] if isinstance(s, dict)
        ]
        rarity_map = dict(base)
        for session in sessions:
            for fish in session.fish:
                if fish.rarity:
                    rarity_map[fish.name] = fish.rarity
        fish = self._fish_list(item.get("fish") or {}, rarity_map=rarity_map)
        issue = _issue(summary) or next((s.issue for s in sessions if s.issue), "")
        if not issue and (summary.get("sessions", 0) or summary.get("catches")) and not sessions:
            issue = "账本缺少场次明细"
        if not issue and summary["radiant_catches"] != sum(s.radiant for s in sessions):
            issue = f"焕彩 {summary['radiant_catches']} 条，场次明细不完整"
        return LedgerDay(
            day=target, issue=issue,
            sessions_count=int(summary.get("sessions") or len(sessions)),
            completed=int(summary.get("completed_sessions") or 0),
            casts=int(summary.get("casts") or 0),
            catches=int(summary.get("catches") or 0),
            gold=int(summary.get("gold_rarity_catches") or 0),
            purple=int(summary.get("purple_catches") or 0),
            gold_border=int(summary.get("gold_catches") or 0),
            radiant=int(summary.get("radiant_catches") or 0),
            new_catches=int(summary.get("new_catches") or 0),
            unidentified=int(summary.get("unidentified_catches") or 0),
            eats=int(summary.get("eats") or 0),
            escaped=int(summary.get("escaped") or 0),
            timeouts=int(summary.get("timeouts") or 0),
            duration_secs=float(summary.get("duration_secs") or 0),
            fish=fish,
            sessions=sessions,
        )

    def _scan(self, raw: dict[str, object]):
        """按 updated_at 从新到旧扫过所有日期桶里的会话原始字典。"""
        days = raw.get("days") or {}
        entries: list[tuple[str, dict[str, object]]] = []
        for item in days.values():
            if not isinstance(item, dict):
                continue
            for session in item.get("sessions") or []:
                if not isinstance(session, dict):
                    continue
                stamp = str(
                    session.get("updated_at")
                    or session.get("ended_at")
                    or session.get("started_at")
                    or ""
                )
                entries.append((stamp, session))
        entries.sort(key=lambda pair: pair[0], reverse=True)
        return entries

    def _rounds(self, raw, *, running):
        """只在轮次查询中回溯跨日切片，日账和原始字典保持不变。"""
        entries = self._scan(raw)
        base = self._base_rarity(raw)
        cuts = {}
        for _, row in entries:
            if row.get('status') == 'completed' and row.get('stop_reason') == '跨日切换':
                end = _time(row.get('ended_at'))
                if end:
                    cuts.setdefault(end, []).append(row)
        for _, row in entries:
            if str(row.get('mode') or '') not in MODE_ACTIONS:
                continue
            if running:
                if row.get('status') != 'running':
                    continue
            elif row.get('status') not in ('completed', 'stopped', 'interrupted') or row.get('stop_reason') == '跨日切换':
                continue
            result = self._session(row, base)
            task = result.meta.get('maa_task_id')
            while task and result.started_at in cuts:
                matches = [r for r in cuts[result.started_at] if r.get('mode') == result.mode
                           and (r.get('meta') or {}).get('maa_task_id') == task]
                if len(matches) != 1:
                    break
                prev = self._session(matches[0], base)
                if not prev.started_at or prev.started_at.timestamp() >= result.started_at.timestamp():
                    break
                result.started_at = prev.started_at
                result.issue = result.issue or prev.issue
                for key in ('duration_secs', 'casts', 'catches', 'gold', 'purple', 'gold_border', 'radiant',
                            'new_catches', 'unidentified', 'eats', 'escaped', 'timeouts', 'red_pauses'):
                    setattr(result, key, getattr(result, key) + getattr(prev, key))
                fish = {f.name: f for f in result.fish}
                for f in prev.fish:
                    if f.name not in fish:
                        fish[f.name] = f
                    else:
                        item = fish[f.name]
                        item.count += f.count
                        item.radiant += f.radiant
                        item.rarity = item.rarity or f.rarity
                result.fish = list(fish.values())
                for name, count in prev.radiant_fish.items():
                    result.radiant_fish[name] = result.radiant_fish.get(name, 0) + count
                for hour, values in prev.hourly.items():
                    bucket = result.hourly.setdefault(hour, {})
                    for key, value in values.items():
                        bucket[key] = bucket.get(key, 0) + value
                result.last_catch = result.last_catch or prev.last_catch
                if result.ended_at and not running:
                    result.duration_secs = result.ended_at.timestamp() - result.started_at.timestamp()
            yield result

    def running_rounds(self, raw):
        return self._rounds(raw, running=True)

    def current_session(self) -> LedgerSession | None:
        raw = self.doc()
        return next(self._rounds(raw, running=True), None) if raw else None

    def last_session(self) -> LedgerSession | None:
        raw = self.doc()
        return next(self._rounds(raw, running=False), None) if raw else None

    def available_days(self) -> list[date]:
        raw = self.doc()
        if raw is None:
            return []
        keys = []
        for key in (raw.get("days") or {}):
            parsed = _date(key)
            if parsed:
                keys.append(parsed)
        return sorted(keys)

    # ---------------------------------------------------------------- 收益
    def estimate(self, fish: list[LedgerFish], minutes: float, weights=DEFAULT_STAR_WEIGHTS) -> ProfitEstimate | None:
        table, version = self.prices.load()
        if not table:
            return None
        w1, w2, w3 = weights
        result = ProfitEstimate(
            weights=(w1, w2, w3), table_version=version,
        )
        total_value = 0.0
        for item in fish:
            entry = table.get(item.name)
            if entry is None:
                result.unpriced += item.count
                continue
            quality, prices = entry
            unit = w1 * prices[0] + w2 * prices[1] + w3 * prices[2]
            value = unit * item.count
            rarity = QUALITY_RARITY.get(quality, "")
            # 以账本给的品质为准，价格表只作为缺失时的兜底
            rarity = item.rarity or rarity
            result.by_rarity[rarity] = int(round(result.by_rarity.get(rarity, 0) + value))
            result.counts[rarity] = result.counts.get(rarity, 0) + item.count
            result.priced += item.count
            total_value += value
        result.total = int(round(total_value))
        hours = minutes / 60.0
        result.per_hour = round(result.total / hours, 1) if hours > 0.05 else 0.0
        return result

    # ---------------------------------------------------------------- 内部
    def _fish_list(self, mapping: object, rarity_map: dict[str, str] | None) -> list[LedgerFish]:
        out: list[LedgerFish] = []
        if not isinstance(mapping, dict):
            return out
        prices, _ = self.prices.load()
        for name, value in mapping.items():
            try:
                if isinstance(value, dict):
                    count = int(value.get("count") or 0)
                    rarity = str(value.get("rarity") or "")
                    radiant = int(value.get("radiant_count") or value.get("radiant") or 0)
                else:
                    count = int(value or 0)
                    rarity = ""
                    radiant = 0
            except (TypeError, ValueError):
                continue
            if rarity_map and not rarity:
                rarity = rarity_map.get(str(name), "")
            if not rarity and str(name) in prices:
                rarity = QUALITY_RARITY.get(prices[str(name)][0], '')
            out.append(LedgerFish(name=str(name), count=count, rarity=rarity, radiant=radiant))
        return out

    def _base_rarity(self, raw: dict[str, object] | None = None) -> dict[str, str]:
        """总账里的鱼种品质，用作会话级 fish_rarity 的兜底。"""
        raw = raw or self.doc()
        if raw is None:
            return {}
        totals = raw.get("totals") or {}
        out: dict[str, str] = {}
        for name, entry in (totals.get("fish") or {}).items():
            if isinstance(entry, dict) and entry.get("rarity"):
                out[str(name)] = str(entry["rarity"])
        return out

    def _session(self, raw: dict[str, object], base_rarity: dict[str, str] | None = None) -> LedgerSession:
        # 会话里的 fish_rarity 可能只覆盖部分鱼种，缺的用总账 fish[].rarity 兜底，
        # 否则金/紫鱼会被误当成白鱼（这正是「金 3 但金栏 0 种」的来源）。
        rarity_map = dict(base_rarity or {})
        rarity_map.update(
            {
                str(k): str(v)
                for k, v in (raw.get("fish_rarity") or {}).items()
                if isinstance(v, str)
            }
        )
        fish = self._fish_list(raw.get("fish") or {}, rarity_map=rarity_map)
        radiant_fish = {
                str(k): int(v)
                for k, v in (raw.get("radiant_fish") or {}).items()
                if type(v) is int and v >= 0
        }
        issue = _issue(raw)
        if not issue and sum(radiant_fish.values()) != raw.get("radiant_catches"):
            issue = f"焕彩 {raw['radiant_catches']} 条，鱼种明细不完整"
        return LedgerSession(
            issue=issue,
            session_id=str(raw.get("session_id") or raw.get("id") or ""),
            mode=str(raw.get("mode") or ""),
            started_at=_time(raw.get("started_at")),
            ended_at=_time(raw.get("ended_at")),
            duration_secs=float(raw.get("duration_secs") or 0),
            status=str(raw.get("status") or "completed"),
            stop_reason=str(raw.get("stop_reason") or ""),
            casts=int(raw.get("casts") or 0),
            catches=int(raw.get("catches") or 0),
            gold=int(raw.get("gold_rarity_catches") or 0),
            purple=int(raw.get("purple_catches") or 0),
            gold_border=int(raw.get("gold_catches") or 0),
            radiant=int(raw.get("radiant_catches") or 0),
            new_catches=int(raw.get("new_catches") or 0),
            unidentified=int(raw.get("unidentified_catches") or 0),
            eats=int(raw.get("eats") or 0),
            escaped=int(raw.get("escaped") or 0),
            timeouts=int(raw.get("timeouts") or 0),
            red_pauses=int(raw.get("red_pauses") or 0),
            fish=fish,
            radiant_fish=radiant_fish,
            hourly={
                str(k): {str(kk): int(vv) for kk, vv in (v or {}).items() if isinstance(vv, (int, float))}
                for k, v in (raw.get("hourly") or {}).items()
                if isinstance(v, dict)
            },
            last_catch=raw.get("last_catch") if isinstance(raw.get("last_catch"), dict) else None,
            meta=raw.get("meta") if isinstance(raw.get("meta"), dict) else {},
        )


def _today() -> date:
    from .. import util

    return util.stat_day()


def _date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
