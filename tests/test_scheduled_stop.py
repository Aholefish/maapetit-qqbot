import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from maapetit_bot import settings, util
from maapetit_bot.core.scheduled_stop import Schedule
from maapetit_bot.core.service import Kernel
from maapetit_bot.sources.runtime import Runtime
from test_remote_start import engine


@pytest.fixture
def case(temp_home, monkeypatch):
    now = datetime.fromisoformat('2026-12-25T20:00:00+08:00')
    clock = NS(now=now)
    monkeypatch.setattr(util, 'now_local', lambda: clock.now)
    e, cfg, snap, send = engine(monkeypatch)
    cfg.ui.remote_stop_enabled = True
    snap.host_born = now.timestamp() - 100
    snap.runtime = Runtime('running', now.timestamp(), ids=(12,))
    snap.current = NS(pid=57, action='fish', started_at=now)
    def cmd(text, owner='owner'):
        return asyncio.run(e.handle(text, owner)).text
    return NS(e=e, cfg=cfg, snap=snap, send=send, clock=clock, cmd=cmd,
              tick=lambda: asyncio.run(e.tick_schedule()))


@pytest.mark.parametrize('arg,minutes', [('5小时', 300), ('5h', 300), ('30分钟', 30), ('90m', 90),
                                        ('1小时30分钟', 90), ('01:00', 300), ('23:30', 210)])
def test_deadline(case, arg, minutes):
    assert '已设置' in case.cmd('/停止 ' + arg)
    assert case.e.schedule.pending.due == (case.clock.now + timedelta(minutes=minutes)).timestamp()
    case.send.assert_not_called()


def test_management(case):
    assert '白名单' in case.cmd('/停止 5h', 'stranger')
    assert '已设置' in case.cmd('5小时后停止')
    assert '已更新' in case.cmd('定时停止 3小时')
    assert '3小时0分钟' in case.cmd('/定时')
    case.cfg.whitelist.append('openid:other')
    assert '创建者' in case.cmd('/取消定时', 'other')
    for text in ('/停止 0分钟', '/停止 24:30', '5小时后停止可以吗？', '/停止 -1h'):
        case.cmd(text)
        assert '3小时0分钟' in case.cmd('/定时')
    assert '已取消' in case.cmd('/取消定时')
    case.e.schedule.restore()
    assert case.e.schedule.pending is None
    case.send.assert_not_called()


def test_restart_and_consume_once(case):
    case.cmd('/停止 5h')
    case.clock.now += timedelta(hours=4)
    case.e.schedule = Schedule()
    case.e.schedule.restore()
    assert '1小时0分钟' in case.cmd('/定时')
    assert case.tick() is None
    case.clock.now += timedelta(hours=1)
    def stop(key):
        assert json.loads(case.e.schedule.path.read_text()) == {'status': 'consumed'}
        case.snap.current = None
        case.snap.runtime = Runtime('idle', finish=case.clock.now.timestamp())
    case.send.side_effect = stop
    assert '已确认' in case.tick()[1]
    case.e.schedule.restore()
    assert case.tick() is None
    case.send.assert_called_once_with('F11')


@pytest.mark.parametrize('change', ['restart', 'expired', 'new_host', 'new_run', 'new_ids', 'revoked', 'disabled', 'idle', 'unknown', 'key'])
def test_do_not_replay(case, change):
    case.cmd('/停止 5小时')
    case.clock.now += timedelta(hours=5)
    if change == 'restart': case.e.schedule.restore()
    if change == 'expired': case.clock.now += timedelta(seconds=61)
    if change == 'new_host': case.snap.host_born += 10
    if change == 'new_run': case.snap.runtime = Runtime('running', case.clock.now.timestamp(), ids=(12,))
    if change == 'new_ids': case.snap.runtime = Runtime('running', case.snap.runtime.start, ids=(13,))
    if change == 'revoked': case.cfg.whitelist = []
    if change == 'disabled': case.cfg.ui.remote_stop_enabled = False
    if change in ('idle', 'unknown'): case.snap.runtime = Runtime(change)
    if change == 'key': case.cfg.ui.remote_stop_hotkey = 'F8'
    case.tick()
    assert case.e.schedule.pending is None
    case.send.assert_not_called()


def test_reboot_before_deadline(case):
    case.cmd('/停止 5h')
    case.clock.now += timedelta(hours=4)
    case.snap.host_born = case.clock.now.timestamp()
    case.e.schedule.restore()
    assert '宿主' in case.tick()[1]
    assert case.e.schedule.pending is None
    case.send.assert_not_called()


def test_write_failure(case, monkeypatch):
    case.cmd('/停止 5h')
    case.clock.now += timedelta(hours=5)
    def fail(*args):
        raise OSError('disk')
    monkeypatch.setattr(settings, '_atomic_write_json', fail)
    with pytest.raises(OSError): case.tick()
    case.send.assert_not_called()


def test_offline_stop_and_reconnect(case):
    case.cmd('/停止 10小时')
    case.clock.now += timedelta(hours=10, seconds=5)
    case.snap.current = None
    case.e.hub.health = lambda: [NS(key='events', ok=False)]
    status = NS(connected=False, mode='botpy')
    k = NS(engine=case.e, _stop=asyncio.Event(), qq=NS(status=status, _active_send=AsyncMock(return_value=True)),
           store=NS(snapshot=lambda: case.cfg), log=NS(info=lambda *args: None))
    async def advance(_):
        if status.connected:
            k._stop.set()
        else:
            case.send.assert_called_once_with('F11')
            status.connected = True
    k._sleep = advance
    asyncio.run(Kernel._scheduled_stop_loop(k))
    k.qq._active_send.assert_awaited_once()
    case.send.assert_called_once_with('F11')
