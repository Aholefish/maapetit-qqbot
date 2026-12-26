"""按宿主 D3 日期桶聚合钓鱼数据。D2 只提供任务成功率。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

from .. import util
from .base import SourceHub
from .events import FishCatch, SessionRecord, action_label, task_category
from .ledger import LedgerSource
from .perf import PerfSource


@dataclass
class DayStats:
    day: date
    catches: int = 0
    casts: int = 0
    gold: int = 0
    purple: int = 0
    sessions: int = 0
    abnormal: int = 0
    active_minutes: float = 0.0
    failed_sessions: int = 0
    total_sessions: int = 0
    fish: dict[str, int] = field(default_factory=dict)
    reasons: dict[str, int] = field(default_factory=dict)

    @property
    def per_hour(self):
        return self.catches * 60 / self.active_minutes if self.active_minutes > 3 else 0.0

    @property
    def success_rate(self):
        return 100 * (1 - self.failed_sessions / self.total_sessions) if self.total_sessions else None

    def as_dict(self):
        return dict(day=self.day.isoformat(), catches=self.catches, casts=self.casts,
                    gold=self.gold, purple=self.purple, sessions=self.sessions, abnormal=self.abnormal,
                    active_minutes=round(self.active_minutes, 1), per_hour=round(self.per_hour, 1),
                    success_rate=round(self.success_rate, 1) if self.total_sessions else None,
                    reasons=dict(self.reasons))


@dataclass
class ModeStat:
    action: str
    label: str
    catches: int = 0
    casts: int = 0
    minutes: float = 0.0
    sessions: int = 0

    @property
    def hit_rate(self):
        if task_category(self.action) == 'assist':
            return None
        return self.catches * 100 / self.casts if self.casts and self.catches <= self.casts else None

    @property
    def per_hour(self):
        return self.catches * 60 / self.minutes if self.minutes > 3 else 0.0

    def as_dict(self):
        return dict(asdict(self), minutes=round(self.minutes, 1), per_hour=round(self.per_hour, 1),
                    hit_rate=round(self.hit_rate, 1) if self.hit_rate is not None else None)


@dataclass
class FishingDay:
    day: date
    sessions: list[SessionRecord] = field(default_factory=list)
    catches: int = 0
    casts: int = 0
    gold: int = 0
    purple: int = 0
    unidentified: int = 0
    eats: int = 0
    footprints: int = 0
    minutes: float = 0.0
    abnormal: int = 0
    fish: dict[str, dict[str, object]] = field(default_factory=dict)
    modes: list[ModeStat] = field(default_factory=list)
    issue: str = ""
    radiant: int = 0

    @property
    def hit_rate(self):
        return self.catches * 100 / self.casts if self.casts and self.catches <= self.casts else None

    @property
    def per_hour(self):
        return self.catches * 60 / self.minutes if self.minutes > 3 else 0.0

    def top_fish(self, limit=8):
        rows = [(name, item['count'], item['rarity']) for name, item in self.fish.items()]
        return sorted(rows, key=lambda row: -row[1])[:limit]

    def rare_fish(self, rarity, limit=6):
        return [(n, c) for n, c, r in self.top_fish(None) if r == rarity][:limit]

    def as_dict(self):
        if self.issue:
            return dict(day=self.day.isoformat(), issue=self.issue)
        return dict(day=self.day.isoformat(), catches=self.catches, casts=self.casts, gold=self.gold,
                    purple=self.purple, radiant=self.radiant, unidentified=self.unidentified,
                    eats=self.eats, footprints=self.footprints, minutes=round(self.minutes, 1),
                    abnormal=self.abnormal, hit_rate=round(self.hit_rate, 1) if self.hit_rate is not None else None,
                    per_hour=round(self.per_hour, 1), modes=[m.as_dict() for m in self.modes],
                    sessions=[dict(action=s.action, label=action_label(s.action),
                                   start=s.started_at.strftime('%H:%M') if s.started_at else '—',
                                   end=s.ended_at.strftime('%H:%M'), minutes=round(s.duration.total_seconds()/60, 1),
                                   casts=s.casts, catches=s.catches, abnormal=s.abnormal,
                                   hit_rate=round(s.catches*100/s.casts, 1) if s.casts and task_category(s.action) != 'assist' else None)
                              for s in self.sessions[-10:]],
                    top_fish=[dict(name=n, count=c, rarity=r) for n, c, r in self.top_fish(10)],
                    gold_fish=[dict(name=n, count=c) for n, c in self.rare_fish('gold')],
                    purple_fish=[dict(name=n, count=c) for n, c in self.rare_fish('purple', 8)])


class HistoryIndex:
    def __init__(self, hub: SourceHub, perf: PerfSource, ledger: LedgerSource | None = None):
        self.hub = hub
        self.perf = perf
        self.ledger = ledger or LedgerSource(hub)

    def invalidate(self):
        """文件签名由共享账本逐次核验，历史层不再保留跨账号缓存。"""

    @staticmethod
    def mode_catches(raw):
        from .ledger import mode_action
        counts = {}
        for bucket in raw['days'].values():
            for row in bucket['sessions']:
                if not isinstance(row, dict) or type(row.get('catches')) is not int:
                    continue
                label = action_label(mode_action(str(row.get('mode') or '')))
                counts[label] = counts.get(label, 0) + row['catches']
        return sorted(counts.items(), key=lambda pair: -pair[1])

    def fishing_day(self, day=None, *, raw=None) -> FishingDay:
        target = day or util.stat_day()
        if raw is None:
            raw = self.ledger.doc()
        if raw is None:
            return FishingDay(target, issue='账本暂不可用，请稍后重试')
        bucket = self.ledger.day(target, raw=raw)
        if bucket is None or bucket.issue:
            return FishingDay(target, issue=bucket.issue if bucket else '')
        result = FishingDay(target, catches=bucket.catches, casts=bucket.casts, gold=bucket.gold,
                            purple=bucket.purple, radiant=bucket.radiant, unidentified=bucket.unidentified,
                            eats=bucket.eats, minutes=bucket.minutes)
        modes = {}
        radiant = {}
        for session in bucket.sessions:
            record = self._record_from_ledger(session)
            result.sessions.append(record)
            result.abnormal += int(record.abnormal)
            mode = modes.setdefault(session.action, ModeStat(session.action, action_label(session.action)))
            mode.sessions += 1
            mode.catches += session.catches
            mode.casts += session.casts
            mode.minutes += session.minutes
            for name, count in session.radiant_fish.items():
                radiant[name] = radiant.get(name, 0) + count
        result.modes = sorted(modes.values(), key=lambda m: -m.catches)
        result.fish = {f.name: dict(count=f.count, rarity=f.rarity, radiant=radiant.get(f.name, 0))
                       for f in bucket.fish}
        return result

    @staticmethod
    def _record_from_ledger(session):
        fish = [FishCatch(name=f.name, count=f.count, rarity=f.rarity,
                          radiant=session.radiant_fish.get(f.name, 0)) for f in session.fish]
        end = session.ended_at or (session.started_at + timedelta(seconds=session.duration_secs)
                                   if session.started_at else util.now_local())
        return SessionRecord(action=session.action, started_at=session.started_at, ended_at=end,
                             casts=session.casts, catches=session.catches, eats=session.eats,
                             gold=session.gold, purple=session.purple, fish=fish,
                             summary=session.stop_reason or session.status,
                             abnormal=session.status == 'interrupted' or (session.status == 'stopped' and
                                 any(word in session.stop_reason for word in ('失败', '异常', '错误'))),
                             reason=session.stop_reason, unidentified=session.unidentified)

    def last_fishing_session(self, days=8):
        session = self.ledger.last_session()
        return self._record_from_ledger(session) if session and not session.issue else None

    @staticmethod
    def session_radiant(record):
        return {f.name: f.radiant for f in record.fish if f.radiant}

    def fishing_series(self, days=5, *, end=None, raw=None):
        end = end or util.stat_day()
        if raw is None:
            raw = self.ledger.doc()
        if raw is None:
            return []
        result = []
        for offset in reversed(range(days)):
            key = (end - timedelta(days=offset)).isoformat()
            if key in raw['days']:
                count = raw['days'][key]['summary'].get('catches')
                if type(count) is int and count >= 0:
                    result.append(dict(day=key, catches=count))
        return result

    def days(self, days=8, now=None, *, raw=None) -> list[DayStats]:
        end = util.stat_day(now)
        if raw is None:
            raw = self.ledger.doc()
        if raw is None:
            return []
        buckets = {}
        for offset in reversed(range(days)):
            target = end - timedelta(days=offset)
            if target.isoformat() not in raw['days']:
                continue
            stat = self.fishing_day(target, raw=raw)
            if stat.issue:
                continue
            item = DayStats(target, stat.catches, stat.casts, stat.gold, stat.purple,
                            raw['days'][target.isoformat()]['summary'].get('sessions', len(stat.sessions)),
                            stat.abnormal, stat.minutes, fish={k: v['count'] for k, v in stat.fish.items()})
            for record in stat.sessions:
                if record.abnormal and record.reason:
                    item.reasons[record.reason] = item.reasons.get(record.reason, 0) + 1
            buckets[target] = item
        for record in self.perf.records():
            if task_category(record.action) == 'assist':
                continue
            item = buckets.get(util.stat_day(record.ended_at))
            if item:
                item.total_sessions += 1
                item.failed_sessions += int(not record.succeeded)
        return list(buckets.values())

    def report(self, days=1, now=None):
        now = now or util.now_local()
        raw = self.ledger.doc()
        history = self.days(days * 2, now, raw=raw) if raw else []
        end = util.stat_day(now)
        first = end - timedelta(days=days-1)
        current = [d for d in history if d.day >= first]
        previous = [d for d in history if d.day < first]
        totals = {key: sum(getattr(d, key) for d in current)
                  for key in ('catches', 'casts', 'gold', 'purple', 'abnormal', 'active_minutes', 'sessions')}

        def rate(rows):
            minutes = sum(d.active_minutes for d in rows)
            return sum(d.catches for d in rows) * 60 / minutes if minutes > 3 else 0.0

        speed, prev = rate(current), rate(previous)
        issue = '' if raw else '账本暂不可用，请稍后重试'
        valid_days = counter = 0
        if raw:
            for offset in range(days*2):
                target = end - timedelta(days=offset)
                if target.isoformat() in raw['days']:
                    counter += 1
                    if not self.ledger.day(target, raw=raw).issue:
                        valid_days += 1
        if raw and valid_days != counter:
            issue = '账本部分日期记录不完整'
        return dict(days=days, current=[d.as_dict() for d in current], totals=totals,
                    per_hour=round(speed, 1), prev_per_hour=round(prev, 1), issue=issue,
                    delta_pct=round((speed-prev)*100/prev, 1) if prev and current else None,
                    has_previous=bool(previous), computed_at=now)
