import asyncio
from datetime import timedelta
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
    now = util.now_local().replace(microsecond=0)
    t = now.timestamp()
    def line(seconds, text):
        return f'{now + timedelta(seconds=seconds):%Y-%m-%d %H:%M:%S} DEBUG [App] 收到 state-changed, kind: {text}\n'
    ready = f'{now:%Y-%m-%d %H:%M:%S} INFO [App] 加载完成, 项目: MaaPetit\n'
    start = ready + line(3, 'preparing') + line(4, 'resource-loading')
    submit = start + f'{now + timedelta(seconds=5):%Y-%m-%d %H:%M:%S} INFO [MAA] 任务已提交, taskIds: [82]\n' + line(5, 'task-progress')
    finish = submit + line(25, 'run-finished')
    rows = [dict(startedAt=(t+3)*1000, finishedAt=(t+24)*1000, tasks=[[82, 'Failed']], outcome='failed')]
    def phase(text, records=()):
        return parse_runtime(text, list(records), t-1, t+60).phase
    assert phase(ready) == 'idle'
    assert phase(start) == 'preparing'
    assert phase(submit) == 'running'
    assert phase(submit + line(9, 'connected')) == 'running'
    assert phase(finish) == 'unknown'
    assert phase(finish, rows) == 'idle'
    assert phase(finish + line(27, 'preparing'), rows) == 'preparing'
    assert phase(finish[:-1], rows) == 'unknown'
    assert parse_runtime(finish, rows, t+26, t+60).phase == 'unknown'
    rows[0]['tasks'] = [[83, 'Failed']]
    assert phase(finish, rows) == 'unknown'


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
    snap = a.state.snapshot()
    snap.current, snap.host_alive = None, True
    for phase, label in [('unknown', '无法确认'), ('running', '运行中'), ('preparing', '准备')]:
        snap.runtime = Runtime(phase)
        text = status_card(snap)
        assert label in text and '没有任务在跑' not in text


def test_failed_history_after_fast_restart(tmp_path):
    import json
    cfg = settings.Config()
    cfg.alerts.host_exit = cfg.alerts.task_stopped = True
    cfg.alerts.failure_streak = cfg.alerts.daily_report = False
    a, sender, events = _engine(tmp_path, cfg)
    t = util.now_local().timestamp()
    a._watch_since = a._failure_cursor = t - 30
    snap = a.state.snapshot()
    snap.host_alive, snap.host_pids, snap.runtime = True, [42], Runtime('running', t-120)
    path = tmp_path / 'config' / 'runs.json'
    path.parent.mkdir(exist_ok=True)
    async def run():
        with patch.object(a.state, 'snapshot', return_value=snap):
            await a.tick()
            snap.host_pids, snap.runtime = [43], Runtime('running', t-3)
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
        await asyncio.sleep(1.9)
        qq._reply.assert_awaited_once()
        assert qq.slow_link()
        assert qq._reply.await_args.args[1] == 'test'
        return True
    qq._upload_and_send = AsyncMock(side_effect=upload)
    asyncio.run(qq._dispatch('owner', '/截图', NS(id='m')))
    qq._upload_and_send.assert_awaited_once()
    assert qq._reply.await_args.kwargs['msg_seq'] != qq._upload_and_send.await_args.kwargs['msg_seq']


def test_stats_upload_overlaps_text():
    qq = QQService.__new__(QQService)
    qq._tokens, qq.log = object(), Mock()
    qq.handle_text = AsyncMock(return_value=NS(intent='stats', images=[b'chart'], text='统计'))
    async def run():
        started = asyncio.Event()
        async def text(message, part, msg_seq):
            assert msg_seq == 1
            await asyncio.wait_for(started.wait(), 1)
        async def upload(openid, image, msg_id, msg_seq):
            assert msg_seq == 2 and image == b'chart'
            started.set()
            return True
        qq._reply, qq._upload_and_send = text, upload
        await qq._dispatch('owner', '/统计', NS(id='m'))
    asyncio.run(run())


def test_screenshot_separate_text_and_picture():
    qq = QQService.__new__(QQService)
    qq._tokens, qq.log = object(), Mock()
    qq.handle_text = AsyncMock(return_value=NS(intent='screenshot', images=[b'image'], text='现场'))
    qq._upload_and_send = AsyncMock(return_value=True)
    qq._reply = AsyncMock()
    asyncio.run(qq._dispatch('owner', '/截图', NS(id='m')))
    qq._upload_and_send.assert_awaited_once_with('owner', b'image', msg_id='m', msg_seq=2, screen=True)
    qq._reply.assert_awaited_once_with(NS(id='m'), '现场', msg_seq=1)
