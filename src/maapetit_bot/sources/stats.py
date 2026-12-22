"""累计渔获视图。与按日、按轮统计共用同一个宿主账本选择器。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from .base import SourceHub

if TYPE_CHECKING:
    from .ledger import LedgerSource

RARITY_LABELS = {"radiant": "焕彩", "gold": "金", "purple": "紫", "": "白"}
RARITY_WEIGHT = {"radiant": 0, "gold": 1, "purple": 2, "": 3, "normal": 3}
REGION_NAMES = {"CN": "国服", "JP": "日服", "KR": "韩服", "TW": "台服", "GLOBAL": "国际服", "SEA": "东南亚服"}


def quality_counts(stats, fish_meta=None):
    """按可核对的鱼种计数；焕彩不重复计入，差额不推算为白品质。"""
    fish = getattr(stats, 'fish', None)
    if not fish:
        unknown = getattr(stats, 'unidentified', 0)
        return stats.gold, stats.purple, max(0, stats.catches - stats.gold - stats.purple - unknown), unknown
    meta = fish_meta or getattr(stats, 'fish_meta', {})
    counts = {'gold': 0, 'purple': 0, '': 0}
    if isinstance(fish, dict):
        rows = ((v.get('rarity'), v.get('count')) for v in fish.values())
    else:
        rows = ((meta.get(f[0], {}).get('rarity'), f[1]) if isinstance(f, tuple)
                else (f.rarity, f.count) for f in fish)
    for rarity, count in rows:
        counts[rarity if rarity in ('gold', 'purple') else ''] += int(count or 0)
    return counts['gold'], counts['purple'], counts[''], max(0, stats.catches - sum(counts.values()))


@dataclass
class FishStat:
    name: str
    count: int = 0
    rarity: str = ""
    last_caught_at: datetime | None = None
    radiant: int = 0

    @property
    def rarity_label(self) -> str:
        return RARITY_LABELS.get(self.rarity, "")

    @property
    def sort_key(self) -> tuple[int, int]:
        return (RARITY_WEIGHT.get(self.rarity, 3), -self.count)


@dataclass
class FishingStats:
    account: str = "default"
    updated_at: datetime | None = None
    active_days: int = 0
    sessions: int = 0
    completed_sessions: int = 0
    casts: int = 0
    catches: int = 0
    gold: int = 0
    purple: int = 0
    gold_border: int = 0
    gold_rarity: int = 0
    radiant: int = 0
    new_catches: int = 0
    unidentified: int = 0
    eats: int = 0
    escaped: int = 0
    timeouts: int = 0
    duration_secs: float = 0.0
    best_per_hour: float = 0.0
    first_recorded_at: datetime | None = None
    fish: list[FishStat] = field(default_factory=list)
    issue: str = ""

    @property
    def hours(self) -> float:
        return self.duration_secs / 3600.0

    @property
    def account_label(self) -> str:
        raw = (self.account or "").strip()
        region, _, uid = raw.partition(":")
        if uid:
            return f"{REGION_NAMES.get(region.upper(), region)} {uid}"
        return raw

    @property
    def avg_per_hour(self) -> float:
        return self.catches / self.hours if self.hours > 0 else 0.0

    def top_fish(self, limit: int = 5) -> list[FishStat]:
        return sorted(self.fish, key=lambda f: f.sort_key)[:limit]

    def rare_fish(self) -> list[FishStat]:
        return [f for f in self.fish if f.rarity in ("gold", "purple") or f.radiant > 0]

    def rarity_groups(self) -> list[tuple[str, list[FishStat]]]:
        groups: dict[str, list[FishStat]] = {"radiant": [], "gold": [], "purple": [], "": []}
        for item in sorted(self.fish, key=lambda f: -f.count):
            if item.radiant > 0:
                groups["radiant"].append(item)
            groups[item.rarity if item.rarity in ("gold", "purple") else ""].append(item)
        return [(key, items) for key, items in groups.items() if items]


class StatsSource:
    def __init__(self, hub: SourceHub, ledger: LedgerSource | None = None) -> None:
        from .ledger import LedgerSource

        self.hub = hub
        self.ledger = ledger or LedgerSource(hub)

    @property
    def stats_dir(self):
        return self.ledger.stats_dir

    def load(self) -> FishingStats | None:
        return self.ledger.stats()

    def snapshot(self) -> dict[str, object]:
        stats = self.load()
        if stats is None or stats.issue:
            return {"ok": False, "detail": stats.issue if stats else "账本不可用"}
        return {
            "ok": True,
            "catches": stats.catches,
            "casts": stats.casts,
            "gold": stats.gold,
            "purple": stats.purple,
            "active_days": stats.active_days,
            "best_per_hour": stats.best_per_hour,
            "avg_per_hour": round(stats.avg_per_hour, 1),
        }
