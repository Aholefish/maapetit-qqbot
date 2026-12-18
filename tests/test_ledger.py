"""账本直连（PRD v2）：日/轮/鱼种/品质/焕彩/收益 全部以宿主账本为准。"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from maapetit_bot import util
from maapetit_bot.sources import HistoryIndex, LedgerSource, PerfSource, SourceHub
from maapetit_bot.sources.ledger import LedgerFish


def _write_ledger(tmp_path, day: date, *, running: bool = False):
    start = util.stat_day_start(day) + timedelta(hours=2)
    end = start + timedelta(minutes=30)
    status = "running" if running else "completed"
    doc = {
        "schema_version": 1,
        "scope": "fishing_stats",
        "account_key": "CN:1",
        "updated_at": end.isoformat(),
        "totals": {
            "active_days": 1,
            "total_sessions": 1,
            "completed_sessions": 0 if running else 1,
            "total_casts": 10,
            "total_catches": 10,
            "total_gold_rarity_catches": 1,
            "total_purple_catches": 3,
            "total_gold_catches": 0,
            "total_radiant_catches": 1,
            "total_unidentified_catches": 1,
            "total_duration_secs": 1800,
            "best_catches_per_hour": 20.0,
            "fish": {
                "月亮鱼": {"count": 1, "rarity": "gold", "radiant_count": 0},
                "赤魟": {"count": 3, "rarity": "purple", "radiant_count": 1},
                "沙丁鱼": {"count": 6, "rarity": ""},
            },
        },
        "days": {
            day.isoformat(): {
                "summary": {
                    "sessions": 1,
                    "completed_sessions": 0 if running else 1,
                    "casts": 10,
                    "catches": 10,
                    "gold_catches": 0,
                    "purple_catches": 3,
                    "gold_rarity_catches": 1,
                    "radiant_catches": 1,
                    "new_catches": 5,
                    "unidentified_catches": 1,
                    "eats": 2,
                    "escaped": 0,
                    "timeouts": 1,
                    "duration_secs": 1800,
                },
                "fish": {"月亮鱼": 1, "赤魟": 3, "沙丁鱼": 6},
                "sessions": [
                    {
                        "session_id": "coastal-test",
                        "mode": "coastal",
                        "started_at": start.isoformat(),
                        "ended_at": None if running else end.isoformat(),
                        "duration_secs": 1800,
                        "status": status,
                        "stop_reason": "",
                        "casts": 10,
                        "catches": 10,
                        "gold_rarity_catches": 1,
                        "purple_catches": 3,
                        "gold_catches": 0,
                        "radiant_catches": 1,
                        "new_catches": 5,
                        "unidentified_catches": 1,
                        "eats": 2,
                        "fish": {"月亮鱼": 1, "赤魟": 3, "沙丁鱼": 6},
                        "fish_rarity": {"月亮鱼": "gold", "赤魟": "purple"},
                        "radiant_fish": {"赤魟": 1},
                        "hourly": {"08": {"catches": 10, "active_secs": 1800}},
                        "last_catch": {"name": "赤魟", "rarity": "purple", "radiant": True},
                        "meta": {"target_quality": "all"},
                    }
                ],
            }
        },
    }
    folder = tmp_path / "config" / "fishing_stats" / "CN"
    folder.mkdir(parents=True)
    (folder / "1.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def _write_prices(tmp_path):
    folder = tmp_path / "resource" / "data"
    folder.mkdir(parents=True)
    (folder / "material_prices.json").write_text(
        json.dumps(
            {
                "version": "test",
                "items": [
                    {"name": "沙丁鱼", "category": "aquatic", "quality": 0, "sellPrices": [15, 17, 20]},
                    {"name": "赤魟", "category": "aquatic", "quality": 2, "sellPrices": [36, 40, 47]},
                    {"name": "月亮鱼", "category": "aquatic", "quality": 3, "sellPrices": [189, 208, 246]},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_ledger_day_session_and_quality(tmp_path):
    day = util.stat_day()
    _write_ledger(tmp_path, day)
    hub = SourceHub(str(tmp_path))
    ledger = LedgerSource(hub)

    stats = ledger.stats()
    assert stats is not None
    assert stats.account == "CN:1"
    assert stats.catches == 10 and stats.casts == 10
    assert stats.gold == 1 and stats.purple == 3 and stats.radiant == 1

    parsed = ledger.day(day)
    assert parsed is not None
    assert parsed.catches == 10 and parsed.radiant == 1
    assert {f.name: f.rarity for f in parsed.fish} == {
        "月亮鱼": "gold",
        "赤魟": "purple",
        "沙丁鱼": "",
    }
    session = parsed.sessions[0]
    assert session.status == "completed"
    assert session.hit_rate == 100.0
    assert session.radiant_fish == {"赤魟": 1}
    assert session.last_catch["radiant"] is True


def test_ledger_current_and_last_session(tmp_path):
    day = util.stat_day()
    _write_ledger(tmp_path, day, running=True)
    hub = SourceHub(str(tmp_path))
    ledger = LedgerSource(hub)
    current = ledger.current_session()
    assert current is not None and current.running
    # 只有正在跑的一轮时，不存在「上一轮」
    assert ledger.last_session() is None


def test_ledger_last_session_after_finish(tmp_path):
    day = util.stat_day()
    _write_ledger(tmp_path, day, running=False)
    hub = SourceHub(str(tmp_path))
    ledger = LedgerSource(hub)
    last = ledger.last_session()
    assert last is not None and last.status == "completed"


def test_ledger_profit_weights(tmp_path):
    day = util.stat_day()
    _write_ledger(tmp_path, day)
    _write_prices(tmp_path)
    hub = SourceHub(str(tmp_path))
    ledger = LedgerSource(hub)
    parsed = ledger.day(day)
    profit = ledger.estimate(parsed.fish, parsed.minutes)
    assert profit is not None
    # 沙丁鱼 15.85、赤魟 37.75、月亮鱼 197.55（按 65:30:5 加权）
    expected = round(6 * 15.85 + 3 * 37.75 + 1 * 197.55)
    assert profit.total == expected
    assert profit.by_rarity["gold"] > 0
    assert profit.priced == 10 and profit.unpriced == 0


def test_history_day_prefers_ledger(tmp_path):
    day = util.stat_day()
    _write_ledger(tmp_path, day)
    hub = SourceHub(str(tmp_path))
    index = HistoryIndex(hub, PerfSource(hub))
    stat = index.fishing_day(day)
    assert stat.catches == 10
    assert stat.fish["赤魟"]["rarity"] == "purple"
    assert stat.fish["赤魟"]["radiant"] == 1
    assert stat.sessions and stat.sessions[0].casts == 10


def test_limit_minutes_respects_host_switch():
    """宿主关闭自定义停止后不再报「上限 7 小时」。"""
    from types import SimpleNamespace

    from maapetit_bot.core.state import LiveState
    from maapetit_bot.sources.events import SessionState

    state = LiveState.__new__(LiveState)
    current = SessionState(
        action="MaaPetit_CoastalFishing",
        started_at=datetime.now().astimezone(),
        last_event_at=datetime.now().astimezone(),
    )

    def host(options):
        return SimpleNamespace(
            tasks=[SimpleNamespace(task_name="fishing_coastal", options=options)]
        )

    def opt(key, value):
        return SimpleNamespace(key=key, value=value)

    # 0.2.6 默认取消上限
    assert state._limit_minutes(current, host([opt("CoastalFishing_CustomStop", "false")])) is None
    # 用户自己的自定义停止配置也仅用于宿主，不映射为机器人的运行时长上限
    assert state._limit_minutes(current, host([
        opt("CoastalFishing_CustomStop", "true"), opt("CoastalFishing_CustomStopLimits", "420 分钟")])) is None
    # 没有配置时不再回落到 420
    assert state._limit_minutes(current, host([])) is None


def test_perf_empty_dir_is_not_error(tmp_path):
    """宿主清理 performance 目录后，空目录不应判为数据源异常。"""
    hub = SourceHub(str(tmp_path))
    perf = PerfSource(hub)
    assert perf.records() == []
    health = {item.key: item for item in hub.health()}
    assert health["perf"].ok is True


def test_today_empty_when_ledger_has_no_bucket(tmp_path):
    """宿主账本没有今天这一桶时，今日统计必须为空，不能把跨夜会话算进来。"""
    yesterday = util.stat_day() - timedelta(days=1)
    _write_ledger(tmp_path, yesterday)

    # 构造一场跨夜会话：昨天 22:58 开始，今天 08:40 结束（日志会把它算到今天）
    start = util.stat_day_start(yesterday) + timedelta(hours=16, minutes=58)
    end = util.stat_day_start(util.stat_day()) + timedelta(hours=2, minutes=40)
    folder = tmp_path / "debug" / "messages"
    folder.mkdir(parents=True, exist_ok=True)
    rows = [
        (start, "开始海岸巡逻自动钓鱼（无限巡逻）……"),
        (end, "海岸巡逻自动钓鱼结束：共抛竿 490 次，完成收竿 490 次；渔获统计：沙丁鱼 ×490。"),
    ]
    with (folder / f"{end:%Y%m%d}-3.log").open("w", encoding="utf-8") as fh:
        for at, message in rows:
            fh.write(
                json.dumps(
                    {
                        "timestamp": at.isoformat(timespec="milliseconds"),
                        "pid": 3,
                        "action": "MaaPetit_CoastalFishing",
                        "message": message,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    hub = SourceHub(str(tmp_path))
    index = HistoryIndex(hub, PerfSource(hub))

    today_stat = index.fishing_day()
    assert today_stat.catches == 0 and not today_stat.sessions, "跨夜会话属于昨天，不算今天"

    y_stat = index.fishing_day(yesterday)
    assert y_stat.catches == 10, "昨天以账本为准"

    days = index.days(5)
    assert all(item.day != util.stat_day() for item in days), "趋势里也不应凭空多出今天"
