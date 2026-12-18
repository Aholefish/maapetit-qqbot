"""仅读取 MaaPetit 宿主的数据源，绝不写入宿主目录。"""

from .base import SourceHealth, SourceHub
from .events import (
    Event,
    EventStream,
    SessionRecord,
    action_label,
    classify,
    parse_fish,
    scan_history,
)
from .history import DayStats, HistoryIndex
from .hostcfg import HostConfigData, HostConfigSource, TaskEntry
from .ledger import (
    DEFAULT_STAR_WEIGHTS,
    LedgerDay,
    LedgerFish,
    LedgerSession,
    LedgerSource,
    ProfitEstimate,
)
from .perf import PerfRecord, PerfSource
from .shots import FailureShot, ShotsSource
from .stats import FishingStats, StatsSource

__all__ = [
    "SourceHub",
    "SourceHealth",
    "Event",
    "EventStream",
    "SessionRecord",
    "action_label",
    "classify",
    "parse_fish",
    "scan_history",
    "DayStats",
    "HistoryIndex",
    "HostConfigData",
    "HostConfigSource",
    "TaskEntry",
    "PerfRecord",
    "PerfSource",
    "LedgerSource",
    "LedgerDay",
    "LedgerFish",
    "LedgerSession",
    "ProfitEstimate",
    "DEFAULT_STAR_WEIGHTS",
    "FailureShot",
    "ShotsSource",
    "FishingStats",
    "StatsSource",
]
