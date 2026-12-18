"""日报/周报聚合：用合成 D1 + D2 文件校验按天归集。"""

import json
from datetime import datetime, timedelta

from maapetit_bot.sources import (
    EventStream,
    HistoryIndex,
    PerfSource,
    SourceHub,
)


def _write_session(folder, when: datetime, casts: int, fish: str, action="MaaPetit_CoastalFishing"):
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"{when:%Y%m%d}-1000.log"
    start = when - timedelta(hours=1)
    lines = [
        {
            "timestamp": start.isoformat(timespec="milliseconds"),
            "pid": 1,
            "action": action,
            "message": "开始海岸巡逻自动钓鱼（自定义停止：最长 420 分钟）……",
        },
        {
            "timestamp": when.isoformat(timespec="milliseconds"),
            "pid": 1,
            "action": action,
            "message": f"海岸巡逻自动钓鱼已停止：共抛竿 {casts} 次，完成收竿 {casts - 2} 次；渔获统计：{fish}。",
        },
    ]
    with log.open("a", encoding="utf-8") as fh:
        for line in lines:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def _write_perf(folder, when: datetime, minutes: float, succeeded=True):
    folder.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "action": "MaaPetit_CoastalFishing",
        "succeeded": succeeded,
        "elapsed_ms": minutes * 60000,
        "agent_cpu_ms": minutes * 6000,
        "counters": {},
    }
    path = folder / f"{when:%Y%m%d-%H%M%S}-000000-abc.json"
    path.write_text(json.dumps(payload), encoding="utf-8")


def _build_host(tmp_path):
    messages = tmp_path / "debug" / "messages"
    perf_dir = tmp_path / "logs" / "performance"
    now = datetime.now().astimezone()
    from test_ledger import _write_ledger
    from maapetit_bot import util
    from copy import deepcopy
    today = util.stat_day_start(util.stat_day(now)) + timedelta(hours=5)
    _write_ledger(tmp_path, today.date())
    path = tmp_path / 'config/fishing_stats/CN/1.json'
    raw = json.loads(path.read_text(encoding='utf8'))
    bucket = raw['days'][today.date().isoformat()]
    raw['days'][(today.date()-timedelta(days=1)).isoformat()] = deepcopy(bucket)
    for item in (bucket['summary'], bucket['sessions'][0]):
        item.update(catches=41, casts=50, duration_secs=5400)
    bucket['fish']['沙丁鱼'] = bucket['sessions'][0]['fish']['沙丁鱼'] = 37
    path.write_text(json.dumps(raw), encoding='utf8')
    yesterday = today - timedelta(days=1)
    _write_session(messages, today, 50, "沙丁鱼 ×30、月亮鱼[金] ×1、赤魟[紫] ×9")
    _write_session(messages, yesterday.replace(day=max(1, yesterday.day)), 30, "沙丁鱼 ×20")
    _write_perf(perf_dir, today, 90)
    _write_perf(perf_dir, yesterday, 60, succeeded=False)
    return SourceHub(str(tmp_path))


def test_days_aggregation(tmp_path):
    hub = _build_host(tmp_path)
    index = HistoryIndex(hub, PerfSource(hub))
    days = index.days(3)
    assert len(days) >= 2
    today_stats = days[-1]
    assert today_stats.catches == 41  # D1 仅有 40，取 D3
    assert today_stats.gold >= 1
    assert today_stats.active_minutes == 90


def test_report_totals_and_delta(tmp_path):
    hub = _build_host(tmp_path)
    index = HistoryIndex(hub, PerfSource(hub))
    report = index.report(1)
    assert report["totals"]["catches"] >= 40
    assert report["per_hour"] > 0
    assert report["has_previous"] is True
    assert "current" in report and report["current"]


def test_empty_host_degrades(tmp_path):
    hub = SourceHub(str(tmp_path))
    index = HistoryIndex(hub, PerfSource(hub))
    assert index.days(3) == []
    report = index.report(1)
    assert report["totals"]["catches"] == 0
    stream = EventStream(hub)
    assert stream.seed() == 0
    assert not hub.healthy()


def test_sparse_week_uses_dates(tmp_path):
    from maapetit_bot import util
    hub = _build_host(tmp_path)
    path = tmp_path / 'config/fishing_stats/CN/1.json'
    raw = json.loads(path.read_text(encoding='utf8'))
    today = util.stat_day()
    raw['days'][(today-timedelta(days=7)).isoformat()] = raw['days'].pop((today-timedelta(days=1)).isoformat())
    path.write_text(json.dumps(raw),encoding='utf8')
    report = HistoryIndex(hub, PerfSource(hub)).report(7)
    assert report['has_previous'] and report['totals']['catches'] == 41
    assert len(report['current']) == 1
