import asyncio
import copy
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from maapetit_bot import settings, util
from maapetit_bot.core.engine import CommandEngine
from maapetit_bot.core.shots import ShotResult
from maapetit_bot.sources.events import Event
from maapetit_bot.render import charts
from test_alerts import _engine, _event
from test_ledger import _write_ledger


def fixture(tmp_path, running, task=42, reason='跨日切换'):
    today = util.stat_day()
    cut = util.stat_day_start(today)
    start = cut - timedelta(hours=4, minutes=46)
    end = cut + timedelta(hours=1, minutes=57)
    _write_ledger(tmp_path, today, running=running)
    path = tmp_path / 'config/fishing_stats/CN/1.json'
    doc = json.loads(path.read_text('utf8'))
    bucket = doc['days'][today.isoformat()]
    last = bucket['sessions'][0]
    last.update(started_at=cut.isoformat(), ended_at=None if running else end.isoformat(),
                meta={'maa_task_id': 42}, duration_secs=7020)
    prior = copy.deepcopy(bucket)
    prior['sessions'][0].update(session_id='previous', started_at=start.isoformat(), ended_at=cut.isoformat(),
                                meta={'maa_task_id': task}, status='completed', stop_reason=reason, duration_secs=17160)
    doc['days'][(today - timedelta(days=1)).isoformat()] = prior
    path.write_text(json.dumps(doc), 'utf8')
    cfg = settings.Config()
    cfg.alerts.notify_completion = True
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    alerts, sender, _ = _engine(tmp_path, cfg)
    return alerts, sender, start, end


@pytest.mark.parametrize('action', ['MaaPetit_Fishing', 'MaaPetit_CoastalFishing'])
def test_running_across_cut(tmp_path, monkeypatch, action):
    a, _, start, end = fixture(tmp_path, True)
    current = SimpleNamespace(action=action, started_at=start, last_message='')
    monkeypatch.setattr(a.state, 'snapshot', lambda *args: SimpleNamespace(current=current, current_label='钓鱼', stats=True,
                                                                                      host_status=SimpleNamespace(phase='running')))
    monkeypatch.setattr(util, 'now_local', lambda: end)
    stats = a.state.round_stats()
    assert stats.started_at == start and stats.catches == stats.casts == 20
    assert stats.radiant_fish == {'赤魟': 2} and stats.purple == 6 and stats.gold == 2
    assert dict(stats.fish) == {'月亮鱼': 2, '赤魟': 6, '沙丁鱼': 12}
    ledger = a.history.ledger
    assert ledger.last_session() is None
    assert ledger.day(util.stat_day(end)).catches == 10
    assert ledger.day(util.stat_day(start)).catches == 10
    command = CommandEngine(None, None, None, None, None, a.history, a.state, None, a.config)
    assert asyncio.run(command.handle('/本轮')).images


def test_finished_across_cut(tmp_path, monkeypatch):
    a, sender, start, end = fixture(tmp_path, False)
    session = a.history.ledger.last_session()
    assert session.started_at == start and session.catches == 20 and session.duration_secs == 24180
    event = Event(at=end, pid=1, action=session.action, kind='session_end', severity='info', message='钓鱼结束')
    asyncio.run(a.handle_new_events([event]))
    assert '6 小时 43 分' in sender.messages[0][0]
    titles = []
    init = charts.Card.__init__
    def watch(self, title, subtitle):
        titles.append(subtitle)
        init(self, title, subtitle)
    monkeypatch.setattr(charts.Card, '__init__', watch)
    command = CommandEngine(None, None, None, None, None, a.history, a.state, None, a.config)
    assert asyncio.run(command.handle('/上轮')).images
    assert '6小时43分钟' in titles[0]


@pytest.mark.parametrize('task, reason', [(43, '跨日切换'), (42, '手动停止')])
def test_distinct_tasks(tmp_path, task, reason):
    a, _, _, _ = fixture(tmp_path, False, task, reason)
    assert a.history.ledger.last_session().catches == 10


@pytest.mark.parametrize('mode', ['ok', 'disabled', 'failure', 'old'])
def test_stopped_screenshot(tmp_path, mode):
    cfg = settings.Config()
    cfg.ui.screenshot_enabled = mode != 'disabled'
    a, sender, _ = _engine(tmp_path, cfg)
    capture = AsyncMock(return_value=ShotResult(True, b'frame', source='onerror' if mode == 'old' else 'screen'))
    if mode == 'failure':
        capture.side_effect = OSError('failed')
    a.shots = SimpleNamespace(capture=capture)
    event = _event('失败现场：主界面被遮挡', action='MaaPetit_CoastalFishing')
    from test_alerts import confirmed_failure
    asyncio.run(confirmed_failure(a, [event, event]))
    (text, images), = sender.messages
    assert '发「日志」看详情' in text and '发「截图」' not in text
    assert images == ([b'frame'] if mode == 'ok' else None)
    if mode == 'disabled':
        capture.assert_not_awaited()
    else:
        capture.assert_awaited_once_with(fresh=True)
