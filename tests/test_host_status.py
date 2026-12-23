from maapetit_bot.core.host_status import HostEvidence, determine_host_status
from maapetit_bot.sources.runtime import Runtime


def test_status_sequence_and_evidence_priority():
    cases = [
        (HostEvidence(0, Runtime("running")), "offline"),
        (HostEvidence(2, Runtime("idle")), "unknown"),
        (HostEvidence(1, Runtime()), "unknown"),
        (HostEvidence(1, Runtime("idle")), "idle"),
        (HostEvidence(1, Runtime("preparing")), "preparing"),
        (HostEvidence(1, Runtime("running")), "running"),
        (HostEvidence(1, Runtime("running", paused=True)), "paused"),
        (HostEvidence(1, Runtime("stopping")), "stopping"),
    ]
    assert [determine_host_status(evidence).phase for evidence, _ in cases] == [
        expected for _, expected in cases
    ]


def test_conflict_is_unknown_even_with_idle_runtime():
    status = determine_host_status(HostEvidence(1, Runtime("idle"), ("ledger_running_without_match",)))
    assert status.phase == "unknown"
    assert "ledger_running_without_match" in status.reason


def test_status_includes_diagnostic_evidence():
    status = determine_host_status(HostEvidence(1, Runtime("running")))
    assert status.evidence == ("process=single", "lifecycle=running")
    assert status.actionable


def test_foreground_pause_resume_and_stop(tmp_path, monkeypatch):
    import asyncio
    from datetime import datetime, timedelta
    from types import SimpleNamespace as NS
    from maapetit_bot import settings, util
    from maapetit_bot.core import state
    from maapetit_bot.render.cards import status_card
    from maapetit_bot.sources.events import SessionState
    from maapetit_bot.sources.perf import PerfRecord
    from test_alerts import _engine

    now = datetime.fromisoformat('2026-12-23T20:15:43').astimezone()
    at = now - timedelta(seconds=10)
    monkeypatch.setattr(util, 'now_local', lambda: now)
    monkeypatch.setattr(state.processes, 'host_processes', lambda: [NS(pid=8, started_at=at.timestamp()-30)])
    cfg = settings.Config.from_dict({'alerts': {'failure_streak': True, 'streak_threshold': 3}})
    cfg.alerts.daily_report = cfg.alerts.periodic_enabled = False
    engine, sender, events = _engine(tmp_path, cfg)
    action = 'MaaPetit_InlandLakeFishing'
    events.current = SessionState(pid=2, action=action, started_at=at, last_event_at=now,
                                  last_message='游戏已离开前台，任务暂停；切回星布谷地后自动继续。')
    monkeypatch.setattr(engine.perf, 'records', lambda: [PerfRecord(action=action, succeeded=False,
        elapsed_ms=10, agent_cpu_ms=1, ended_at=at-timedelta(minutes=i), source='test', counters={}) for i in range(7)])
    monkeypatch.setattr(engine.state, '_task_status', lambda *_: [state.TaskStatus('fish', '鱼塘自动钓鱼', True, '', 'running')])
    debug = tmp_path / 'debug'
    debug.mkdir(exist_ok=True)
    text = f'{at:%Y-%m-%d %H:%M:%S} INFO [MAA] 任务已提交, taskIds: [7]\n'
    for marker, label in [('running', '运行中'), ('paused', '已暂停'), ('paused', '已暂停'),
                          ('task-progress', '运行中'), ('stopping', '正在停止')]:
        text += f'{now:%Y-%m-%d %H:%M:%S} DEBUG [App] 收到 state-changed, kind: {marker}\n'
        (debug/'client-main.log').write_text(text, encoding='utf8')
        assert label in status_card(engine.state.snapshot(0))
        snap = engine.state.snapshot(0)
        asyncio.run(engine.handle_runtime_transitions(engine.state.observe(snap)))
        assert not engine.state.observe(snap)
        asyncio.run(engine.tick())
    assert [r.kind for r in engine.history_records] == ['session_paused', 'session_resumed']
    assert len(sender.messages) == 2
    assert not any('已停止' in text or '连续失败' in text for text, _ in sender.messages)


def test_failure_reason_without_diagnostics():
    from maapetit_bot.render.cards import failure_reason
    raw = '失败现场：{"observations":"' + 'x'*400 + '","reason":"丢失白线停止任务"}'
    assert failure_reason(raw) == '丢失白线停止任务'
    assert failure_reason('失败现场：丢失白线停止任务') == '丢失白线停止任务'
    for text in ('失败现场：{"stage":', '{"detail":{}}', '{"stage":"abc"}'):
        assert '具体原因暂不可用' in failure_reason(text)


def test_new_session_blocks_old_idle():
    evidence = HostEvidence(1, Runtime('idle', 10, 20), session_start=21, born=9)
    assert determine_host_status(evidence).phase == 'unknown'


def test_early_summary_waits_for_final_result(tmp_path):
    import asyncio
    from dataclasses import replace
    from datetime import datetime, timedelta
    from maapetit_bot import settings
    from maapetit_bot.sources.events import Event
    from test_alerts import _engine

    end = datetime.fromisoformat('2026-12-23T20:23:17+08:00')
    start = end - timedelta(minutes=2)
    for result in ('failed', 'stopped', 'completed'):
        cfg = settings.Config()
        cfg.alerts.notify_completion = True
        engine, sender, _ = _engine(tmp_path, cfg)
        engine._monitor_started = start.timestamp() - 10
        action = 'MaaPetit_InlandLakeFishing'
        engine._start_event = Event(start, 1, action, '开始', kind='session_start')
        summary = Event(end, 1, action, '鱼塘自动钓鱼已停止：共抛竿 3 次；渔获统计：沙丁鱼 ×2。', kind='session_end')
        snap = replace(engine.state.snapshot(), host_alive=True, host_pids=[1], runtime=Runtime('stopping', start.timestamp()))
        asyncio.run(engine.handle_new_events([summary], snapshot=snap))
        assert not sender.messages
        final = replace(snap, runtime=Runtime('idle', start.timestamp(), end.timestamp(), result))
        asyncio.run(engine.observe_run(final))
        asyncio.run(engine.observe_run(final))
        assert len(sender.messages) == int(result == 'completed')
        if sender.messages:
            assert '2 分钟' in sender.messages[0][0]
