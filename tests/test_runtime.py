import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import pytest
from maapetit_bot import util, settings
from maapetit_bot.sources.runtime import Runtime, parse_runtime
from maapetit_bot.sources.events import Event
from maapetit_bot.render.cards import status_card
from maapetit_bot.platform.qq import QQService
from test_alerts import _engine, _event
from test_remote_start import engine


def test_actual_lifecycle_sequence():
    runtime_log = (Path(__file__).parent / 'fixtures' / 'runtime-lifecycle.log').read_text(encoding='utf-8')
    # fixture timestamps are deterministic; the parser receives an explicit window.
    # The fixture has local wall times without a UTC offset, just like client-main.log.
    base = datetime(2026, 12, 20, 9).astimezone()
    t = base.timestamp()
    rows = []
    def phase(text, records=()):
        return parse_runtime(text, list(records), t - 1, t + 900).phase
    assert phase(runtime_log) == 'running'
    paused = parse_runtime('\n'.join(runtime_log.splitlines()[:5]) + '\n', [], t - 1, t + 900)
    assert paused.phase == 'running' and paused.paused
    resumed = parse_runtime('\n'.join(runtime_log.splitlines()[:6]) + '\n', [], t - 1, t + 900)
    assert resumed.phase == 'running' and not resumed.paused
    rows = [dict(startedAt=(t + 602) * 1000, finishedAt=(t + 624) * 1000, tasks=[[99, 'Failed']], outcome='failed')]
    finished = runtime_log + '2026-12-20 09:10:25 DEBUG [App] 收到 state-changed, kind: run-finished\n'
    assert phase(finished, rows) == 'idle'
    assert parse_runtime(finished, rows, t + 901, t + 900).phase == 'unknown'
    rows[0]['tasks'] = [[83, 'Failed']]
    assert phase(finished, rows) == 'unknown'


@pytest.mark.parametrize('phase', ['running', 'preparing', 'unknown', 'idle'])
def test_failure_does_not_close_session_or_send(tmp_path, phase):
    a, sender, events = _engine(tmp_path, settings.Config())
    event = _event('动作返回失败')
    events._ingest(Event(event.at, event.pid, event.action, '开始任务', kind='session_start'))
    session = events.current
    events._ingest(event)
    assert session and events.current is session and not events.sessions
    a.shots = NS(capture=AsyncMock())
    async def run():
        with patch.object(a.state, 'snapshot', return_value=NS(host_pids=[6], runtime=Runtime(phase, outcome='completed'))), patch('asyncio.sleep', new_callable=AsyncMock):
            await a.handle_new_events([event])
            await asyncio.gather(*a._stop_checks.values())
    asyncio.run(run())
    a.shots.capture.assert_not_awaited()
    assert not sender.messages


def test_restarted_during_capture(tmp_path):
    cfg = settings.Config()
    cfg.ui.screenshot_enabled = True
    a, sender, _ = _engine(tmp_path, cfg)
    e = _event('失败现场：异常')
    t = e.at.timestamp()
    snap = NS(host_pids=[4], runtime=Runtime('idle', t-9, t, 'failed'), current=None, today_minutes=0)
    async def capture(fresh):
        assert fresh
        snap.runtime = Runtime('running', t+1)
        return NS(ok=True, source='screen', jpeg=b'test')
    a.shots = NS(capture=AsyncMock(side_effect=capture))
    async def run():
        with patch.object(a.state, 'snapshot', return_value=snap), patch('asyncio.sleep', new_callable=AsyncMock):
            await a.handle_new_events([e])
            await asyncio.gather(*a._stop_checks.values())
    asyncio.run(run())
    a.shots.capture.assert_awaited_once()
    assert not sender.messages


def test_idle_overrides_stale_ledger(monkeypatch):
    e, cfg, snap, send = engine(monkeypatch)
    e.events.current = NS(pid=333)
    e.history.ledger._scan = lambda raw: [('', {'status':'running'})]
    asyncio.run(e.handle('/启动', 'owner'))
    send.assert_called_once()


def test_no_session_not_idle(tmp_path):
    a, _, _ = _engine(tmp_path, settings.Config())
    from dataclasses import replace
    snap = replace(a.state.snapshot(), current=None, host_alive=True, host_pids=[42])
    for phase, label in [('unknown', '无法确认'), ('running', '运行中'), ('preparing', '准备')]:
        snap = replace(snap, runtime=Runtime(phase))
        text = status_card(snap)
        assert label in text and '没有任务在跑' not in text


def test_failed_history_after_fast_restart(tmp_path):
    import json
    cfg = settings.Config()
    cfg.alerts.host_exit = cfg.alerts.task_stopped = True
    cfg.alerts.daily_report = False
    a, sender, events = _engine(tmp_path, cfg)
    t = util.now_local().timestamp()
    a._watch_since = a._failure_cursor = t - 30
    from dataclasses import replace
    snap = replace(a.state.snapshot(), host_alive=True, host_pids=[42], runtime=Runtime('running', t-120))
    path = tmp_path / 'config' / 'runs.json'
    path.parent.mkdir(exist_ok=True)
    async def run():
        with patch.object(a.state, 'snapshot', return_value=snap):
            await a.tick()
            a.state.snapshot.return_value = replace(snap, host_pids=[43], runtime=Runtime('running', t-3))
            path.write_text('[{')  # 宿主还没写完，下一次轮询必须能恢复
            await a.tick()
            assert len(sender.messages) == 1
            path.write_text(json.dumps([dict(startedAt=(t-120)*1000, finishedAt=(t-age)*1000, outcome=result)
                                        for age,result in [(40,'failed'),(10,'stopped'),(8,'failed')]]))
            await a.tick()
            await a.tick()
    asyncio.run(run())
    assert len(sender.messages) == 2
    assert '重新启动' in sender.messages[0][0]
    assert '异常结束' in sender.messages[1][0] and sender.messages[1][1] is None


def test_slow_upload_does_not_cancel_image():
    qq = QQService.__new__(QQService)
    qq._tokens, qq.log = object(), Mock()
    qq.handle_text = AsyncMock(return_value=NS(intent='screenshot', images=[b'image'], text='test'))
    qq._reply = AsyncMock()
    async def upload(*args, **kwargs):
        qq._slow_until = 10**9
        qq._reply.assert_awaited_once()
        assert qq.slow_link()
        assert qq._reply.await_args.args[1] == 'test'
        return True
    qq._upload_and_send = AsyncMock(side_effect=upload)
    asyncio.run(qq._dispatch('owner', '/截图', NS(id='m')))
    qq._upload_and_send.assert_awaited_once()
    assert qq._reply.await_args.kwargs['msg_seq'] != qq._upload_and_send.await_args.kwargs['msg_seq']


def test_screenshot_separate_text_and_picture():
    qq = QQService.__new__(QQService)
    qq._tokens, qq.log = object(), Mock()
    qq.handle_text = AsyncMock(return_value=NS(intent='screenshot', images=[b'image'], text='现场'))
    qq._upload_and_send = AsyncMock(return_value=True)
    qq._reply = AsyncMock()
    asyncio.run(qq._dispatch('owner', '/截图', NS(id='m')))
    qq._upload_and_send.assert_awaited_once_with('owner', b'image', msg_id='m', msg_seq=2, screen=True)
    qq._reply.assert_awaited_once_with(NS(id='m'), '现场', msg_seq=1)


def test_missing_run_finished_does_not_poison_later_run():
    """历史缺失 run-finished 时，下一轮开始后应恢复 running 而不是永久 unknown。"""
    now = util.now_local().replace(microsecond=0)
    t = now.timestamp()

    def line(sec, text):
        return f"{now + timedelta(seconds=sec):%Y-%m-%d %H:%M:%S} DEBUG [App] 收到 state-changed，已刷新运行时状态, kind: {text}\n"

    def submit(sec, ids):
        return f"{now + timedelta(seconds=sec):%Y-%m-%d %H:%M:%S} INFO [MAA] 任务已提交, taskIds: [{ids}]\n"

    # 第一轮有开始、有提交、缺少 run-finished；随后新一轮重新开始并提交
    text = (
        line(0, "preparing") + submit(1, 11) + line(2, "task-progress")
        + line(60, "resource-loading") + submit(61, 22) + line(62, "task-progress")
    )
    rt = parse_runtime(text, [], t - 1, t + 90)
    assert (rt.phase, rt.ids) == ("running", (22,))


def test_conflicting_submissions_in_current_run_still_unknown():
    now = util.now_local().replace(microsecond=0)
    t = now.timestamp()

    def submit(sec, ids):
        return f"{now + timedelta(seconds=sec):%Y-%m-%d %H:%M:%S} INFO [MAA] 任务已提交, taskIds: [{ids}]\n"

    def line(sec, kind):
        return f"{now + timedelta(seconds=sec):%Y-%m-%d %H:%M:%S} DEBUG [App] 收到 state-changed，已刷新运行时状态, kind: {kind}\n"

    text = line(0, "preparing") + submit(1, 11) + submit(3, 12)
    assert parse_runtime(text, [], t - 1, t + 30).phase == "unknown"


def test_snapshot_recovers_running_session_from_ledger(tmp_path, monkeypatch):
    """机器人重启后日志尾部没有启动行，也能用宿主运行态 + 账本恢复 /状态 与 /本轮。"""
    from test_ledger import _write_ledger
    from maapetit_bot.sources import (
        HostConfigSource, PerfSource, SourceHub, StatsSource,
    )
    from maapetit_bot.sources.events import EventStream, Event, SessionState
    from maapetit_bot.sources.runtime import Runtime
    from maapetit_bot.core import state as state_mod
    from maapetit_bot.core.state import LiveState

    day = util.stat_day()
    _write_ledger(tmp_path, day, running=True)
    hub = SourceHub(str(tmp_path))
    events = EventStream(hub)
    perf = PerfSource(hub)
    stats = StatsSource(hub)
    history = __import__("maapetit_bot.sources.history", fromlist=["HistoryIndex"]).HistoryIndex(hub, perf, stats.ledger)
    state = LiveState(hub, events, perf, stats, HostConfigSource(hub), history)
    start = (util.stat_day_start(day) + timedelta(hours=2)).timestamp()
    fixed_now = datetime.fromtimestamp(start + 120).astimezone()
    monkeypatch.setattr(util, 'now_local', lambda: fixed_now)
    monkeypatch.setattr(state_mod, "read_runtime", lambda *a: Runtime("running", start))
    monkeypatch.setattr(
        state_mod.processes, "host_processes",
        lambda: [state_mod.processes.HostProcess(42, "MaaPetit.exe")],
    )
    snap = state.snapshot(max_age=0)
    assert snap.runtime.phase == "running"
    assert snap.current is not None and snap.current.action == "MaaPetit_CoastalFishing"
    assert (snap.progress_catches, snap.progress_casts) == (10, 10)
    assert "运行中" in status_card(snap) and "暂时无法确认" not in status_card(snap)
    # 恢复出的会话尚未知道事件流 PID，收到进度事件后应绑定 PID
    at = util.now_local()
    assert events.current is None
    assert state.observe(snap) == []
    assert events.current is not snap.current
    events.current.last_event_at = at
    events._ingest(Event(at=at, pid=77, action="MaaPetit_CoastalFishing",
                         message="第 11 竿检测到咬钩图标。", kind="progress"))
    assert events.current.pid == 77
    rnd = state.round_stats(max_age=0)
    assert rnd.active and not rnd.issue and rnd.catches == 10 and rnd.fish
