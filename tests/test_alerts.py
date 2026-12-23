"""告警引擎：去重、免打扰、停止告警文案。"""

import asyncio
import time
from datetime import datetime, timedelta

from maapetit_bot import settings
from maapetit_bot.core.alerts import AlertEngine, _session_key
from maapetit_bot.sources.runtime import Runtime
from maapetit_bot.core.state import LiveState
from maapetit_bot.sources import (
    EventStream,
    HistoryIndex,
    HostConfigSource,
    PerfSource,
    SourceHub,
    StatsSource,
)
from maapetit_bot.sources.events import classify, Event, SessionState


class FakeSender:
    def __init__(self):
        self.messages = []

    async def __call__(self, text, images=None):
        self.messages.append((text, images))


def _engine(tmp_path, cfg: settings.Config, host_path=None):
    hub = SourceHub(str(host_path or tmp_path))
    events = EventStream(hub)
    perf = PerfSource(hub)
    stats = StatsSource(hub)
    hostcfg = HostConfigSource(hub)
    history = HistoryIndex(hub, perf)
    state = LiveState(hub, events, perf, stats, hostcfg, history)
    sender = FakeSender()
    engine = AlertEngine(state, events, perf, history, lambda: cfg, send=sender)
    return engine, sender, events


def _event(message, action="MaaPetit_AutoCook", severity=None, kind=None):
    now = datetime.now().astimezone()
    if kind is None:
        inferred_severity, kind = classify(action, message)
        severity = severity or inferred_severity
    return __import__("maapetit_bot.sources.events", fromlist=["Event"]).Event(
        at=now,
        pid=1,
        action=action,
        message=message,
        severity=severity,
        kind=kind,
    )


async def confirmed_failure(engine, events):
    from unittest.mock import patch, AsyncMock
    from types import SimpleNamespace as NS
    from maapetit_bot.sources.runtime import Runtime
    t = events[0].at.timestamp()
    snap = NS(runtime=Runtime('idle', t-30, t, 'failed'), host_pids=[42], current=None, today_minutes=0)
    with patch.object(engine.state, 'snapshot', return_value=snap), patch('asyncio.sleep', new_callable=AsyncMock) as delay:
        await engine.handle_new_events(events)
        await asyncio.gather(*engine._stop_checks.values())
        assert 4.5 < delay.await_args.args[0] <= 5


def test_critical_failure_alerts_once(tmp_path):
    cfg = settings.Config()
    engine, sender, _ = _engine(tmp_path, cfg)

    async def run():
        message = '失败现场：{"stage": "coastal_hidden_hud_stuck", "reason": "主界面工具栏持续被未知界面遮挡"}'
        event = _event(message, action="MaaPetit_CoastalFishing", severity="critical", kind="failure")
        await confirmed_failure(engine, [event, event])
        await confirmed_failure(engine, [event])
        assert len(sender.messages) == 1
        assert "已停止" in sender.messages[0][0]
        assert "主界面工具栏持续被未知界面遮挡" in sender.messages[0][0]
        assert "MXU" not in sender.messages[0][0]

    asyncio.run(run())


def test_safe_stop_is_completion_not_failure(tmp_path):
    """材料耗尽安全停止：不推失败告警，开启完成通知时推「已完成」。"""
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    cfg.alerts.notify_completion = True
    engine, sender, _ = _engine(tmp_path, cfg)

    async def run():
        message = "「开始烹饪」按钮当前不可用（材料已耗尽或未满足配方，共完成 37 轮），自动做菜安全停止。"
        await engine.handle_new_events([_event(message, severity="info", kind="session_end")])
        assert len(sender.messages) == 1
        assert "已完成" in sender.messages[0][0]
        assert "共完成 37 轮烹饪" in sender.messages[0][0]

    asyncio.run(run())


def test_normal_completion_not_sent_by_default(tmp_path):
    cfg = settings.Config()
    engine, sender, _ = _engine(tmp_path, cfg)

    async def run():
        message = "海岸巡逻自动钓鱼已停止：共抛竿 50 次，完成收竿 48 次；渔获统计：沙丁鱼 ×30。"
        await engine.handle_new_events([_event(message, severity="info", kind="session_end")])
        assert sender.messages == []

    asyncio.run(run())


def test_quiet_hours_suppress_non_critical(tmp_path):
    cfg = settings.Config()
    cfg.alerts.quiet_enabled = True
    cfg.alerts.quiet_start = "00:00"
    cfg.alerts.quiet_end = "23:59"
    cfg.alerts.notify_completion = True
    engine, sender, _ = _engine(tmp_path, cfg)

    async def run():
        message = "海岸巡逻自动钓鱼已停止：共抛竿 5 次；渔获统计：沙丁鱼 ×1。"
        await engine.handle_new_events([_event(message, severity="info", kind="session_end")])
        assert sender.messages == []
        critical = _event(
            '失败现场：{"stage": "coastal_hidden_hud_stuck", "reason": "主界面被遮挡"}',
            action="MaaPetit_CoastalFishing",
            severity="critical",
            kind="failure",
        )
        await confirmed_failure(engine, [critical])
        assert len(sender.messages) == 1

    asyncio.run(run())


def test_stopped_alert_disabled(tmp_path):
    cfg = settings.Config()
    cfg.alerts.task_stopped = False
    engine, sender, _ = _engine(tmp_path, cfg)

    async def run():
        await engine.handle_new_events([_event(
            "「开始烹饪」按钮变为不可用，自动做菜安全停止。",
            severity="info",
            kind="stopping",
        )])
        assert sender.messages == []

    asyncio.run(run())


def test_failure_streak_is_not_a_lifecycle_alert(temp_home, host_path=None):
    """性能连续失败不应绕过宿主生命周期发送停止告警。"""
    import asyncio
    from datetime import datetime, timedelta

    from maapetit_bot import settings
    from maapetit_bot.core.alerts import AlertEngine
    from maapetit_bot.core.state import LiveState
    from maapetit_bot.sources import EventStream, HistoryIndex, HostConfigSource, PerfSource, SourceHub, StatsSource
    from maapetit_bot.sources.perf import PerfRecord

    hub = SourceHub(str(temp_home))
    events = EventStream(hub)
    perf = PerfSource(hub)
    history = HistoryIndex(hub, perf)
    stats = StatsSource(hub)
    hostcfg = HostConfigSource(hub)
    state = LiveState(hub, events, perf, stats, hostcfg, history)
    cfg = settings.Config()
    cfg.alerts.daily_report = False
    sent: list[str] = []

    async def send(text, images):
        sent.append(text)

    engine = AlertEngine(state, events, perf, history, lambda: cfg, send)

    now = datetime.now().astimezone()
    records = [
        PerfRecord(
            action="MaaPetit_CoastalFishing",
            succeeded=False,
            elapsed_ms=60000,
            agent_cpu_ms=1000,
            ended_at=now - timedelta(minutes=i),
            source="test",
            counters={},
        )
        for i in range(4)
    ]
    perf.records = lambda: records  # type: ignore[assignment]

    class FakeSnap:
        host_alive = True
        current = None
        tasks = []

    state.snapshot = lambda max_age=1.0: FakeSnap()  # type: ignore[assignment]
    asyncio.run(engine.tick())
    assert sent == [], "任务未在运行时不应推送连续失败"


def test_radiant_catch_notification(temp_home):
    """钓到焕彩个体时立刻单独推送，不受静默时段限制。"""
    import asyncio
    from datetime import datetime

    from maapetit_bot import settings
    from maapetit_bot.core.alerts import AlertEngine
    from maapetit_bot.core.state import LiveState
    from maapetit_bot.sources import EventStream, HistoryIndex, HostConfigSource, PerfSource, SourceHub, StatsSource
    from maapetit_bot.sources.events import Event

    hub = SourceHub(str(temp_home))
    events = EventStream(hub)
    perf = PerfSource(hub)
    history = HistoryIndex(hub, perf)
    state = LiveState(hub, events, perf, StatsSource(hub), HostConfigSource(hub), history)
    cfg = settings.Config()
    cfg.alerts.quiet_enabled = True
    cfg.alerts.quiet_start = "00:00"
    cfg.alerts.quiet_end = "23:59"  # 全天静默，验证 critical 仍可发出
    sent: list[str] = []

    async def send(text, images):
        sent.append(text)

    engine = AlertEngine(state, events, perf, history, lambda: cfg, send)
    event = Event(
        seq=1,
        pid=1,
        at=datetime.now().astimezone(),
        action="MaaPetit_CoastalFishing",
        message="第 247 竿触发新图鉴/渔获气泡「赤魟」【焕彩】（红线控线 4 次）。",
        severity="info",
        kind="radiant",
    )
    asyncio.run(engine.handle_new_events([event]))
    assert len(sent) == 1
    assert "恭喜主人钓到了[焕彩]赤魟*1" in sent[0]
    from maapetit_bot.render.cards import alert_radiant
    assert '[焕彩]食蚊鱼*1' in alert_radiant('食蚊鱼', 667)
    assert "清理背包时注意不要清掉焕彩" in sent[0]


def test_periodic_status_push(temp_home):
    """开启定时推送后，任务运行期间按间隔推状态；任务开始时可立即推一条。"""
    import asyncio
    from datetime import datetime

    from maapetit_bot import settings
    from maapetit_bot.core.alerts import AlertEngine
    from maapetit_bot.core.state import LiveState
    from maapetit_bot.sources import EventStream, HistoryIndex, HostConfigSource, PerfSource, SourceHub, StatsSource
    from maapetit_bot.sources.events import Event

    hub = SourceHub(str(temp_home))
    events = EventStream(hub)
    perf = PerfSource(hub)
    history = HistoryIndex(hub, perf)
    state = LiveState(hub, events, perf, StatsSource(hub), HostConfigSource(hub), history)
    cfg = settings.Config()
    cfg.alerts.daily_report = False
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = "00:00"
    cfg.alerts.periodic_enabled = True
    cfg.alerts.periodic_minutes = 1
    cfg.alerts.periodic_on_start = True
    sent: list[str] = []

    async def send(text, images):
        sent.append(text)

    engine = AlertEngine(state, events, perf, history, lambda: cfg, send)

    class Cur:
        started_at = datetime.now().astimezone()
        action = "MaaPetit_CoastalFishing"
        label = "海岸巡逻自动钓鱼"

    class Snap:
        at = datetime.now().astimezone()
        host_alive = True
        host_pids = [1]
        runtime = Runtime('running')
        current = Cur()
        current_label = "海岸巡逻自动钓鱼"
        elapsed_seconds = 600
        limit_minutes = 0
        progress_catches = 30
        progress_casts = 31
        session_events = []
        stats = None
        qq_connected = True
        health_warning = ""
        tasks = []
        today_sessions = 1
        today_minutes = 10
        remaining_minutes = None

    state.snapshot = lambda max_age=1.0: Snap()  # type: ignore[assignment]

    start_event = Event(
        seq=1, pid=1, at=Cur.started_at,
        action="MaaPetit_CoastalFishing",
        message="海岸巡逻自动钓鱼已启动…",
        severity="info", kind="session_start",
    )
    asyncio.run(engine.handle_new_events([start_event]))
    assert sent, "任务开始时应当推送一条状态"

    asyncio.run(engine.tick())
    assert len(sent) == 1, "刚推过不应立刻重复"

    engine._last_periodic -= 120  # 模拟已经过了一个间隔
    asyncio.run(engine.tick())
    assert len(sent) == 2, "到达间隔后应再推一条"


def test_start_notification_is_independent_of_periodic_status_options(tmp_path):
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    cfg.alerts.periodic_on_start = True
    cfg.alerts.periodic_enabled = False
    cfg.alerts.status_screenshot = False
    engine, sender, _ = _engine(tmp_path, cfg)
    event = _event('开始执行任务, 数量: 1', action='MaaPetit_CoastalFishing', severity='info', kind='session_start')
    async def run():
        await engine.handle_new_events([event])
    asyncio.run(run())
    assert len(sender.messages) == 1
    assert '海岸巡逻自动钓鱼' in sender.messages[0][0]


def test_run_observer_start_and_completion(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock
    from maapetit_bot.sources.runtime import Runtime
    from maapetit_bot.render import cards
    cfg = settings.Config()
    cfg.alerts.notify_completion = True
    cfg.alerts.quiet_start, cfg.alerts.quiet_end = '00:00', '23:59'
    engine, sender, _ = _engine(tmp_path, cfg)
    from dataclasses import replace
    snap = replace(engine.state.snapshot(), host_alive=True, host_pids=[22])
    monkeypatch.setattr(engine.state, 'snapshot', lambda **kw: snap)
    capture = AsyncMock(return_value=NS(ok=True, source='screen', jpeg=b'fresh'))
    engine.shots = NS(capture=capture)
    first = datetime(2026, 12, 20, 9, 30).astimezone()
    engine._monitor_started = first.timestamp() - 1
    async def run():
        nonlocal snap
        for offset in (0, 125):
            at = first + timedelta(seconds=offset)
            task = NS(action='MaaPetit_InlandLakeFishing', pid=22, started_at=at, last_message='开始', last_event_at=at)
            snap = replace(snap, current=task, current_label='鱼塘自动钓鱼', runtime=Runtime('running', at.timestamp()))
            await engine.observe_run(snap)
            await engine.observe_run(snap)
            assert sender.messages[-1] == (cards.status_card(snap), [b'fresh'])
            snap = replace(snap, current=None, runtime=Runtime('idle', at.timestamp(), at.timestamp()+120, 'completed'))
            await engine.observe_run(snap)
            await engine.observe_run(snap)
            assert '已完成' in sender.messages[-1][0] and '2 分钟' in sender.messages[-1][0]
            assert '上轮' in sender.messages[-1][0] and sender.messages[-1][1] is None
    asyncio.run(run())
    assert len(sender.messages) == 4 and capture.await_count == 2
    capture.assert_awaited_with(fresh=True)


def test_pause_resume_notifications(tmp_path):
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    engine, sender, _ = _engine(tmp_path, cfg)
    engine.state.events.current = SessionState(action='MaaPetit_CoastalFishing', started_at=datetime.now().astimezone(), last_event_at=datetime.now().astimezone())
    async def run():
        await engine.handle_runtime_transitions([('paused', 100, (1, 100)), ('resumed', 110, (1, 100))])
    asyncio.run(run())
    assert [text for text, _ in sender.messages] == [
        '任务已暂停 · 海岸巡逻自动钓鱼', '任务已恢复 · 海岸巡逻自动钓鱼'
    ]


def test_restarted_bot_seeds_existing_session_without_duplicate_start(tmp_path):
    cfg = settings.Config()
    cfg.alerts.periodic_on_start = True
    engine, sender, events = _engine(tmp_path, cfg)
    started = datetime.now().astimezone() - timedelta(minutes=5)
    events.current = SessionState(
        action="MaaPetit_CoastalFishing", started_at=started,
        last_event_at=started, pid=0,
    )
    engine.seed_existing_session()
    event = Event(
        at=started, pid=42, action="MaaPetit_CoastalFishing",
        message="海岸巡逻自动钓鱼已启动…", severity="info", kind="session_start",
    )
    asyncio.run(engine.handle_new_events([event]))
    assert sender.messages == []


def test_controlled_repeat_start_in_same_second_keeps_interval(tmp_path, monkeypatch):
    from unittest.mock import patch
    from maapetit_bot.core import state as state_mod
    monkeypatch.setattr(state_mod.processes, 'host_processes', lambda: [state_mod.processes.HostProcess(1, 'MaaPetit.exe')])
    cfg = settings.Config()
    cfg.alerts.periodic_enabled = True
    cfg.alerts.periodic_on_start = False
    cfg.alerts.periodic_minutes = 1
    cfg.alerts.daily_report = False
    cfg.alerts.silent_task = False
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    engine, sender, _ = _engine(tmp_path, cfg)
    start = engine.state.snapshot().at
    engine.state.events.current = SessionState(action='MaaPetit_InlandLakeFishing', started_at=start, last_event_at=start, pid=1)
    event = Event(at=start, pid=1, action='MaaPetit_InlandLakeFishing', message='开始', severity='info', kind='session_start')
    with patch('maapetit_bot.core.alerts.time.monotonic', return_value=300), \
         patch('maapetit_bot.core.alerts.util.in_range', return_value=False):
        asyncio.run(engine.handle_new_events([event]))
        asyncio.run(engine.tick())
        from types import SimpleNamespace
        snap = SimpleNamespace(current=engine.state.events.current, host_alive=True, at=start,
                               runtime=Runtime('running'), host_pids=[1],
                               health_warning='', elapsed_seconds=0, current_label='', tasks=[],
                               today_sessions=0, today_minutes=0, limit_minutes=None,
                               progress_catches=None, progress_casts=None, stats=None, qq_connected=True,
                               session_events=[])
        with patch('maapetit_bot.core.alerts.time.monotonic', return_value=301), patch.object(engine.state, 'snapshot', return_value=snap):
            asyncio.run(engine.tick())
            assert not sender.messages
            asyncio.run(engine.handle_new_events([event]))
            assert engine._last_periodic >= 300
            engine._last_periodic = 0.0
            with patch('maapetit_bot.core.alerts.time.monotonic', return_value=200):
                asyncio.run(engine.tick())
                asyncio.run(engine.tick())
            assert len(sender.messages) == 1 and engine.history_records[-1].kind == 'status_periodic', [(r.kind,r.status,r.detail) for r in engine.history_records]


def test_duplicate_start_event_sends_one_status_with_screenshot(tmp_path):
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    cfg.alerts.periodic_on_start = True
    sender = FakeSender()
    hub = SourceHub(str(tmp_path))
    events = EventStream(hub)
    perf = PerfSource(hub)
    history = HistoryIndex(hub, perf)
    state = LiveState(hub, events, perf, StatsSource(hub), HostConfigSource(hub), history)

    class Shot:
        calls = 0

        async def capture(self, *, fresh=False):
            self.calls += 1
            return type("Result", (), {"ok": True, "jpeg": b"jpeg"})()

    shot = Shot()
    engine = AlertEngine(state, events, perf, history, lambda: cfg, sender, shots=shot)
    from maapetit_bot.sources.events import Event

    event = Event(
        at=datetime.now().astimezone(), pid=1, action="MaaPetit_CoastalFishing",
        message="开始海岸巡逻自动钓鱼", severity="info", kind="session_start",
    )
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = "00:00"

    async def run():
        await engine.handle_new_events([event, event])

    asyncio.run(run())
    assert len(sender.messages) == 1
    assert sender.messages[0][1] == [b"jpeg"]
    assert shot.calls == 1


def test_near_duplicate_start_with_different_pid_sends_one_status(tmp_path):
    """同一轮的时间略有偏差或 PID 变化时，仍只发送一次图文启动通知。"""
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    cfg.alerts.periodic_on_start = True
    sender = FakeSender()
    hub = SourceHub(str(tmp_path))
    events = EventStream(hub)
    perf = PerfSource(hub)
    history = HistoryIndex(hub, perf)
    state = LiveState(hub, events, perf, StatsSource(hub), HostConfigSource(hub), history)

    class Shot:
        calls = 0

        async def capture(self, *, fresh=False):
            self.calls += 1
            return type("Result", (), {"ok": True, "jpeg": b"jpeg", "source": "screen"})()

    shot = Shot()
    engine = AlertEngine(state, events, perf, history, lambda: cfg, sender, shots=shot)
    started = datetime.now().astimezone()
    first = Event(
        at=started, pid=11, action="MaaPetit_CoastalFishing",
        message="开始海岸巡逻自动钓鱼", severity="info", kind="session_start",
    )
    duplicate = Event(
        at=started + timedelta(seconds=3), pid=22, action=first.action,
        message=first.message, severity="info", kind="session_start",
    )

    asyncio.run(engine.handle_new_events([first, duplicate]))
    assert len(sender.messages) == 1
    assert sender.messages[0][1] == [b"jpeg"]
    assert shot.calls == 1


def test_concurrent_start_status_sends_one_text_and_one_image(tmp_path):
    """并发进入状态发送路径时，第二次调用不能再生成或投递附件。"""
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    cfg.alerts.periodic_on_start = True
    sender = FakeSender()
    hub = SourceHub(str(tmp_path))
    events = EventStream(hub)
    perf = PerfSource(hub)
    history = HistoryIndex(hub, perf)
    state = LiveState(hub, events, perf, StatsSource(hub), HostConfigSource(hub), history)

    class Shot:
        calls = 0

        async def capture(self, *, fresh=False):
            self.calls += 1
            await asyncio.sleep(0)
            return type("Result", (), {"ok": True, "jpeg": b"jpeg", "source": "screen"})()

    shot = Shot()
    engine = AlertEngine(state, events, perf, history, lambda: cfg, sender, shots=shot)
    session = "MaaPetit_CoastalFishing:stable-session"

    async def run():
        await asyncio.gather(
            engine._send_status("status_start", session),
            engine._send_status("status_start", session),
        )

    asyncio.run(run())
    assert len(sender.messages) == 1
    assert sender.messages[0][1] == [b"jpeg"]
    assert shot.calls == 1


def test_daily_report_after_startup_time_is_sent_and_retried(tmp_path):
    from unittest.mock import patch

    cfg = settings.Config()
    cfg.ui.report_time = "08:00"
    engine, sender, _ = _engine(tmp_path, cfg)
    now = datetime.now().astimezone().replace(hour=9, minute=0, second=0, microsecond=0)

    class Snap:
        host_alive = True
        current = None
        tasks = []

    engine.state.snapshot = lambda max_age=1.0: Snap()
    from test_ledger import _write_ledger
    _write_ledger(tmp_path, now.date() - timedelta(days=1))
    original_send = engine.send
    attempts = 0

    async def flaky(text, images=None):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary send failure")
        await original_send(text, images)

    engine.send = flaky
    class Store:
        def update(self, **values):
            cfg.daily_report_sent_on = values["daily_report_sent_on"]

    engine.config_store = Store()
    with patch("maapetit_bot.core.alerts.util.now_local", return_value=now):
        asyncio.run(engine.tick())
        assert engine._last_daily == ""
        asyncio.run(engine.tick())
        assert attempts == 1 and engine._retry_at > 0
        engine._retry_at = 0
        asyncio.run(engine.tick())
        asyncio.run(engine.tick())
        assert attempts == 2
    assert engine._last_daily == now.date().isoformat()
    assert len(sender.messages) == 1


def test_daily_report_uses_yesterday(tmp_path):
    """早报固定推昨天（06:00 统计日），并带昨日长图。"""
    import json

    from maapetit_bot import util

    day = util.stat_day() - timedelta(days=1)
    start = util.stat_day_start(day) + timedelta(hours=1)
    end = start + timedelta(minutes=30)
    folder = tmp_path / "debug" / "messages"
    folder.mkdir(parents=True)
    rows = [
        (start, "开始海岸巡逻自动钓鱼（无限巡逻）……"),
        (end, "海岸巡逻自动钓鱼结束：共抛竿 10 次，完成收竿 10 次；渔获统计：沙丁鱼 ×10。"),
    ]
    with (folder / f"{end:%Y%m%d}-1.log").open("w", encoding="utf-8") as fh:
        for at, message in rows:
            fh.write(
                json.dumps(
                    {
                        "timestamp": at.isoformat(timespec="milliseconds"),
                        "pid": 1,
                        "action": "MaaPetit_CoastalFishing",
                        "message": message,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    from test_ledger import _write_ledger
    _write_ledger(tmp_path, day)
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    engine, sender, _ = _engine(tmp_path, cfg)
    asyncio.run(engine._send_daily())
    assert sender.messages, "日报应该被发送"
    text, images = sender.messages[0]
    assert "日报" in text
    assert f"{day:%m-%d}" in text, "日期应是昨天"
    assert "沙丁鱼" not in text and "前五" not in text
    assert "焕彩 1 条：赤魟 1" in text
    assert images, "有场次时应附昨日长图"


def test_last_fishing_session_and_radiant(tmp_path):
    """上轮取最近已结束的账本会话，忽略日志中的冲突数字。"""
    import json

    from maapetit_bot import util
    from maapetit_bot.sources import HistoryIndex, PerfSource, SourceHub

    today = util.stat_day()
    start = util.stat_day_start(today) + timedelta(hours=1)
    end = start + timedelta(minutes=20)
    folder = tmp_path / "debug" / "messages"
    folder.mkdir(parents=True)
    rows = [
        (start, "开始海岸巡逻自动钓鱼（无限巡逻）……", None),
        (start + timedelta(minutes=5), "第 3 竿触发新图鉴/渔获气泡「赤魟」【焕彩】（红线控线 1 次）。", "radiant"),
        (end, "海岸巡逻自动钓鱼结束：共抛竿 8 次，完成收竿 8 次；渔获统计：赤魟[紫] ×3、沙丁鱼 ×5。", None),
    ]
    with (folder / f"{end:%Y%m%d}-2.log").open("w", encoding="utf-8") as fh:
        for at, message, _tag in rows:
            fh.write(
                json.dumps(
                    {
                        "timestamp": at.isoformat(timespec="milliseconds"),
                        "pid": 2,
                        "action": "MaaPetit_CoastalFishing",
                        "message": message,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    hub = SourceHub(str(tmp_path))
    index = HistoryIndex(hub, PerfSource(hub))
    from test_ledger import _write_ledger
    assert index.last_fishing_session() is None
    _write_ledger(tmp_path, today)
    record = index.last_fishing_session()
    assert record is not None
    assert record.casts == 10 and record.catches == 10
    assert index.session_radiant(record) == {"赤魟": 1}


def test_partial_delivery_skips_successes():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from maapetit_bot.platform.qq import QQService
    cfg = settings.Config()
    cfg.whitelist = ['openid:alice', 'openid:bob']
    service = SimpleNamespace(config=lambda: cfg, status=SimpleNamespace(mode='botpy'),
                              _openids_seen={'removed'}, _tokens=object(), _write_outbox=Mock(),
                              _active_send=AsyncMock(return_value=True),
                              _upload_and_send=AsyncMock(side_effect=[True, False, True]))
    done = set()
    def send():
        return asyncio.run(QQService.broadcast(service, '日报', [b'png'], delivered=done))
    assert not send() and send()
    assert service._active_send.await_count == 2
    assert [c.args[0] for c in service._upload_and_send.await_args_list] == ['alice', 'bob', 'bob']
    service.status.mode = 'mock'
    assert not send()
    service.status.mode = 'botpy'
    cfg.whitelist = []
    service._openids_seen.clear()
    assert not send()
    assert service._write_outbox.call_count == 2


async def _record_status(sender, text, images=None):
    sender.messages.append((text, images))
    return not (images and images[-1] == b'new')


def test_status_restart_and_screenshot_fallback(tmp_path):
    from unittest.mock import patch
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from dataclasses import replace
    from maapetit_bot.sources.events import Event
    cfg = settings.Config()
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    cfg.alerts.periodic_enabled = True
    engine, sender, _ = _engine(tmp_path,cfg)
    engine.send = sender
    step = iter([SimpleNamespace(ok=True, jpeg=b'old', source='onerror'), RuntimeError(),
                 SimpleNamespace(ok=True, jpeg=b'new', source='screen')])
    async def capture_once(*, fresh=False):
        item = next(step)
        if isinstance(item, Exception):
            raise type(item)(str(item))
        return item
    capture = AsyncMock(side_effect=capture_once)
    engine.shots = SimpleNamespace(capture=capture)
    now = datetime.now().astimezone()
    start = Event(at=now, pid=1, action='MaaPetit_InlandLakeFishing', message='开始', severity='info', kind='session_start')
    asyncio.run(engine.handle_new_events([start,
        replace(start, kind='session_end'), replace(start, pid=2, at=now+timedelta(seconds=1)),
        replace(start, pid=3, at=now+timedelta(seconds=2))]))
    before = len(sender.messages)
    assert capture.await_count == 2
    with patch('maapetit_bot.core.alerts.util.now_local', return_value=now + timedelta(minutes=2)), \
         patch('maapetit_bot.core.alerts.util.in_range', return_value=False):
        asyncio.run(engine._send_status('status_periodic','periodic', dedupe_key='periodic-check'))
    assert len(sender.messages) == before + 1, [(r.kind, r.status, r.detail) for r in engine.history_records]
    assert sender.messages[-1][1] == [b'new'], [(r.kind, r.status, r.detail) for r in engine.history_records]
    cfg.alerts.status_screenshot = False
    with patch('maapetit_bot.core.alerts.util.now_local', return_value=now + timedelta(minutes=4)), \
         patch('maapetit_bot.core.alerts.util.in_range', return_value=False):
        asyncio.run(engine._send_status('status_periodic','disabled',dedupe_key='disabled'))
    assert len(sender.messages) == before + 2 and sender.messages[-1][1] is None and capture.await_count == 3


def test_daily_quiet_unavailable_recovery_and_restart(tmp_path,monkeypatch):
    from maapetit_bot import util
    from test_ledger import _write_ledger
    now = util.now_local().replace(hour=9,minute=0)
    monkeypatch.setattr(util,'now_local',lambda:now)
    cfg = settings.Config()
    cfg.alerts.quiet_enabled = True
    cfg.alerts.quiet_start, cfg.alerts.quiet_end = '08:00','10:00'
    engine,sender,_ = _engine(tmp_path,cfg)
    asyncio.run(engine._tick_daily())
    assert engine._daily_quiet and not sender.messages
    cfg.alerts.quiet_end = '08:00'
    asyncio.run(engine._tick_daily())
    assert engine._retry_at and not engine._last_daily and not sender.messages
    _write_ledger(tmp_path,util.stat_day()-timedelta(days=1))
    engine._retry_at = 0
    asyncio.run(engine._tick_daily())
    assert len(sender.messages) == 1 and engine._last_daily == now.date().isoformat()
    cfg.daily_report_sent_on = engine._last_daily
    restarted,other,_ = _engine(tmp_path,cfg)
    asyncio.run(restarted._tick_daily())
    assert not other.messages


