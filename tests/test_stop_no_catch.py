import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from maapetit_bot import settings, util
from maapetit_bot.core import alerts
from maapetit_bot.core.engine import STOP_DEGRADE
from maapetit_bot.core.router import ALIASES
from maapetit_bot.win32.hotkey import HotkeyError
from maapetit_bot.web.app import WebConsole
from maapetit_bot.web.templates import CONSOLE_HTML
from test_remote_start import engine
from test_alerts import _engine


@pytest.fixture
def running(monkeypatch):
    e, cfg, snap, send = engine(monkeypatch)
    from maapetit_bot.sources.runtime import Runtime
    snap.runtime = Runtime('running')
    snap.current = NS(pid=57, action='fish', started_at=util.now_local())
    cfg.ui.remote_stop_enabled = True
    return e, cfg, snap, send


@pytest.mark.parametrize('cmd', [*ALIASES['stop'], '/停止', '／停止'])
def test_stop(running, cmd):
    e, cfg, snap, send = running
    cfg.ui.remote_stop_enabled = False
    assert asyncio.run(e.handle(cmd, 'owner')).text == STOP_DEGRADE
    send.assert_not_called()
    cfg.ui.remote_stop_enabled = True
    def stopped(key):
        snap.current = None
        snap.runtime = NS(phase='idle', finish=util.now_local().timestamp())
    send.side_effect = stopped
    assert '已确认' in asyncio.run(e.handle(cmd, 'owner')).text
    send.assert_called_once_with('F11')


@pytest.mark.parametrize('case', ['offline', 'multi', 'idle', 'events', 'ledger', 'outsider', 'pid', 'action', 'started_at', 'key', 'disabled', 'owner_removed', '/开始自动流 2', '/停止自动流', '为什么停止了', '启动任务'])
def test_block(running, case, monkeypatch):
    e, cfg, snap, send = running
    if case == 'offline': snap.host_alive = False
    if case == 'multi': snap.host_pids.append(2)
    if case in ('idle', 'events', 'ledger'): snap.current = None
    if case == 'events': e.events.current = object()
    if case == 'ledger': e.history.ledger._scan = lambda raw: [('', {'status': 'running'})]

    async def change(seconds):
        if case == 'pid':
            snap.host_pids = [2]
            snap.current.pid = 2
        if case == 'action': snap.current.action = 'other'
        if case == 'started_at': snap.current.started_at = util.now_local().replace(year=2031)
        if case == 'key': cfg.ui.remote_stop_hotkey = 'F8'
        if case == 'disabled': cfg.ui.remote_stop_enabled = False
        if case == 'owner_removed': cfg.whitelist = []
    monkeypatch.setattr(asyncio, 'sleep', change)
    cmd = '/停止' if case.isascii() else case
    result = asyncio.run(e.handle(cmd, 'other' if case == 'outsider' else 'owner'))
    assert result.text
    if case in ('events', 'ledger'): assert '无法确认' in result.text
    send.assert_not_called()


@pytest.mark.parametrize('err', [HotkeyError, OSError, None])
def test_timeout_and_cooldown(running, err):
    e, cfg, snap, send = running
    cfg.ui.remote_stop_hotkey = 'Alt+F11'
    send.side_effect = err
    result = asyncio.run(e.handle('/停止', 'owner')).text
    assert ('未确认快捷键' if err else '暂未确认') in result
    assert '冷却' in asyncio.run(e.handle('/停止', 'owner')).text
    send.assert_called_once_with('Alt+F11')


def test_concurrent(running, monkeypatch):
    e, _, _, send = running
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        async def hold(seconds):
            entered.set()
            await release.wait()
        monkeypatch.setattr(asyncio, 'sleep', hold)
        first = asyncio.create_task(e.handle('停止', 'owner'))
        await asyncio.wait_for(entered.wait(), 2)
        second = await e.handle('停', 'owner')
        release.set()
        await first
        assert '正在处理' in second.text
    asyncio.run(run())
    send.assert_called_once()


def test_stop_master_blocks_local_and_qq(running):
    e, cfg, snap, send = running
    cfg.ui.stop_hotkey_enabled = False
    from maapetit_bot.core.router import route
    for local in (True, False):
        assert '快捷键已关闭' in asyncio.run(e._stop('owner', route('/停止'), local=local)).text
    send.assert_not_called()


def test_api(temp_home):
    store = settings.ConfigStore()
    web = WebConsole(NS(store=store, qq=None))
    routes = {m: r.endpoint for r in web.app.routes if r.path == '/api/settings' for m in r.methods}
    get, post = routes['GET'], routes['POST']
    async def run():
        defaults = await get()
        assert defaults['remote_stop_hotkey'] == 'F11'
        assert defaults['quiet_enabled'] is False and defaults['stop_hotkey_enabled'] is True
        assert (await post({'quiet_enabled': True, 'stop_hotkey_enabled': False}))['ok']
        saved = settings.ConfigStore().load()
        assert saved.alerts.quiet_enabled and not saved.ui.stop_hotkey_enabled
        assert (await post({'remote_stop_hotkey': 'F9', 'quiet_enabled': 'false'})).status_code == 400
        assert (await get())['remote_stop_hotkey'] == 'F11'
        for field in ['remote_stop_enabled', 'no_catch']:
            assert defaults[field] is False and CONSOLE_HTML.count(field) >= 2
            for v in ['true', 'false', 1, 0, None]:
                assert (await post({field: v})).status_code == 400
        assert CONSOLE_HTML.count('remote_stop_hotkey') >= 2
        assert CONSOLE_HTML.count('id="s-start-hotkey"') == 1
        assert CONSOLE_HTML.count('id="s-stop-hotkey"') == 1
        assert 'id="control-start"' in CONSOLE_HTML and 'id="control-stop"' in CONSOLE_HTML
        for v in ['Win+R', 'Alt+F4', 'F5', 'F12', 'Alt+Alt+F11']:
            assert (await post({'remote_stop_hotkey': v})).status_code == 400
        store.config.ui.remote_stop_hotkey = 'Legacy+Key'
        store.save(store.config)
        assert await post({'no_catch': True}) == {'ok': True}
        assert (await get())['remote_stop_hotkey'] == 'Legacy+Key'
        for value in ['F11', 'f11', 'alt+shift+f11']:
            assert await post({'remote_stop_hotkey': value, 'remote_stop_enabled': True}) == {'ok': True}
            assert (await get())['remote_stop_hotkey'] == ('F11' if len(value) == 3 else 'Alt+Shift+F11')
        restored = settings.ConfigStore().load()
        assert restored.alerts.no_catch and restored.ui.remote_stop_enabled
        assert restored.ui.remote_stop_hotkey == 'Alt+Shift+F11'
    asyncio.run(run())


@pytest.fixture
def fishing(tmp_path, monkeypatch):
    cfg = settings.Config()
    cfg.alerts.no_catch = True
    e, sender, _ = _engine(tmp_path, cfg)
    clock = NS(now=0, quiet=False)
    monkeypatch.setattr(alerts, 'time', NS(monotonic=lambda: clock.now))
    monkeypatch.setattr(alerts, '_quiet', lambda *a: clock.quiet)
    task = NS(pid=1, action='MaaPetit_InlandLakeFishing', started_at=util.now_local())
    from maapetit_bot.sources.runtime import Runtime
    snap = NS(host_alive=True, host_pids=[1], runtime=Runtime('running'), current=task, progress_catches=0)
    path = e.state.hostcfg.config_path
    path.parent.mkdir(parents=True, exist_ok=True)

    def write(name='fishing_inland_lake', enabled=True, value=True):
        item = dict(taskName=name, enabled=enabled, optionValues={'SharedFishing_NoCatchNotify': dict(type='switch', value=value)})
        path.write_text(json.dumps(dict(instances=[dict(tasks=[dict(item, enabled=False)]), dict(tasks=[item])])), encoding='utf8')
        e.state.hostcfg._cache = None
    write()

    def advance(seconds):
        async def run():
            await e._tick_no_catch(snap)
            end = clock.now + seconds
            while clock.now < end:
                clock.now = min(end, clock.now + 5)
                await e._tick_no_catch(snap)
        asyncio.run(run())
    return NS(e=e, messages=sender.messages, cfg=cfg, clock=clock, snap=snap, task=task, write=write, advance=advance)


@pytest.mark.parametrize('action,name,label', [('Coastal', 'coastal', '海岸'), ('InlandLake', 'inland_lake', '鱼塘'), ('BazaarBridge', 'bazaar_bridge', '星空街市绕桥')])
def test_cycles(fishing, action, name, label):
    f = fishing
    f.task.action = 'MaaPetit_' + action + 'Fishing'
    f.write('fishing_' + name)
    f.advance(299)
    assert not f.messages
    f.advance(1)
    assert f.e.history_records[-1].kind == 'no_catch'
    assert label + '钓鱼 · 连续 5 分钟无渔获' in f.messages[0][0]
    assert '任务仍在运行，请检查钓鱼位置和鱼竿。' in f.messages[0][0]
    f.advance(30)
    f.snap.progress_catches += 1
    f.advance(299)
    assert len(f.messages) == 1
    f.advance(1)
    assert len(f.messages) == 2


@pytest.mark.parametrize('case', ['bot', 'host', 'disabled', 'invalid', 'offline', 'ended', 'ledger', 'mute', 'MaaPetit_Fishing', 'MaaPetit_Exploration', 'auto_cook'])
def test_no_catch_reset(fishing, case):
    f = fishing
    f.advance(295)
    if case == 'bot': f.cfg.alerts.no_catch = False
    elif case == 'host': f.write(value=False)
    elif case == 'disabled': f.write(enabled=False)
    elif case == 'invalid': f.write(value='true')
    elif case == 'offline': f.snap.host_alive = False
    elif case == 'ended': f.snap.current = None
    elif case == 'ledger': f.snap.progress_catches = None
    elif case == 'mute': f.e.enabled = False
    else: f.task.action = case
    f.advance(310)
    f.write()
    f.cfg.alerts.no_catch = f.snap.host_alive = f.e.enabled = True
    f.snap.current = f.task
    f.task.action = 'MaaPetit_InlandLakeFishing'
    f.snap.progress_catches = 0
    f.advance(299)
    assert not f.messages
    f.advance(1)
    assert len(f.messages) == 1


def test_quiet_and_switch(fishing):
    f = fishing
    f.clock.quiet = True
    f.advance(300)
    assert f.e._no_catch.notified and not f.messages
    f.clock.quiet = False
    f.advance(310)
    assert not f.messages
    f.task.pid += 1
    f.advance(299)
    assert not f.messages
    f.advance(1)
    assert len(f.messages) == 1
