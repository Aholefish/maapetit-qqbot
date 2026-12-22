import asyncio
import ctypes
from datetime import timedelta
from types import SimpleNamespace as NS
from unittest.mock import Mock, AsyncMock

import pytest
from maapetit_bot import settings, util
from maapetit_bot.core.engine import CommandEngine
from maapetit_bot.win32 import hotkey


@pytest.mark.parametrize('value', ['A', 'Enter', 'Win+F10', 'Alt+F4+F10', 'Ctrl+Ctrl+F10', 'F5', 'F12', '', 'Alt+F4'])
def test_invalid_keys(value):
    # Alt+F4 must never be forwarded to the foreground application.
    with pytest.raises(hotkey.HotkeyError):
        hotkey.normalize_hotkey(value)


def test_keyboard_order(monkeypatch):
    sent = []
    api = NS(OpenInputDesktop=lambda *a: 1, SwitchDesktop=lambda *a: True,
             CloseDesktop=lambda *a: None, GetAsyncKeyState=lambda *a: 0)
    def send(n, pointer, size):
        item = ctypes.cast(pointer, ctypes.POINTER(hotkey.INPUT)).contents
        sent.append((item.ki.wVk, item.ki.dwFlags))
        return 1
    api.SendInput = send
    monkeypatch.setattr(hotkey, '_user32', lambda: api)
    hotkey.send_start_hotkey('Ctrl+Alt+F10')
    assert sent == [(17, 0), (18, 0), (121, 0), (121, 2), (18, 2), (17, 2)]
    sent.clear()
    def fail(n, pointer, size):
        item = ctypes.cast(pointer, ctypes.POINTER(hotkey.INPUT)).contents
        sent.append((item.ki.wVk, item.ki.dwFlags))
        return 0 if (item.ki.wVk, item.ki.dwFlags) == (18, 0) else 1
    api.SendInput = fail
    with pytest.raises(hotkey.HotkeyError):
        hotkey.send_start_hotkey('Ctrl+Alt+F10')
    assert sent == [(17, 0), (18, 0), (17, 2)]
    api.GetAsyncKeyState = lambda *a: 0x8000
    sent.clear()
    with pytest.raises(hotkey.HotkeyError):
        hotkey.send_start_hotkey('Ctrl+Alt+F10')
    assert not sent


def engine(monkeypatch):
    cfg = settings.Config()
    cfg.whitelist = ['openid:owner']
    cfg.ui.remote_start_enabled = True
    terminal = NS(pid=1, kind='session_end', at=util.now_local()-timedelta(minutes=2))
    events = NS(current=None, last_event=lambda: terminal, recent=lambda *a: [terminal])
    hub = NS(health=lambda: [NS(key='events', ok=True)])
    ledger = NS(doc=lambda: {'days': {}}, _scan=lambda raw: [])
    from maapetit_bot.sources.runtime import Runtime
    snap = NS(host_pids=[1], host_alive=True, current=None, current_label='钓鱼', runtime=Runtime('idle'))
    state = NS(snapshot=lambda **kw: snap)
    e = CommandEngine(hub, events, None, None, None, NS(ledger=ledger), state, None, lambda: cfg)
    send = Mock()
    monkeypatch.setattr('maapetit_bot.core.engine.send_start_hotkey', send)
    monkeypatch.setattr('maapetit_bot.core.engine.asyncio.sleep', AsyncMock())
    return e, cfg, snap, send


def test_start_and_duplicates(monkeypatch):
    e, cfg, snap, send = engine(monkeypatch)
    async def run():
        first, second = await asyncio.gather(e.handle('/启动', 'owner'), e.handle('启动', 'owner'))
        assert '未确认' in first.text
        assert '未重复' in second.text
        send.assert_called_once_with('Ctrl+Alt+F10')
    asyncio.run(run())
    cfg2 = settings.Config.from_dict(cfg.to_dict())
    assert cfg2.ui.remote_start_enabled and cfg2.ui.remote_start_hotkey == 'Ctrl+Alt+F10'
    assert not settings.Config.from_dict({}).ui.remote_start_enabled


def test_eight_second_cooldown(monkeypatch):
    e, _, _, send = engine(monkeypatch)
    clock = [100.0]
    monkeypatch.setattr('maapetit_bot.core.engine.time.monotonic', lambda: clock[0])
    async def run():
        await e.handle('/启动', 'owner')
        send.assert_called_once()
        clock[0] = 107.99
        reply = await e.handle('/启动', 'owner')
        assert '8 秒' in reply.text
        send.assert_called_once()
        clock[0] = 108.0
        await e.handle('/启动', 'owner')
        assert send.call_count == 2
    asyncio.run(run())


def test_change_and_confirmation(monkeypatch):
    e, _, snap, send = engine(monkeypatch)
    calls = []
    def snapshot(**kw):
        calls.append(1)
        if len(calls) == 2:
            snap.runtime = NS(phase='running')
        return snap
    e.state.snapshot = snapshot
    reply = asyncio.run(e.handle('/启动', 'owner'))
    send.assert_not_called()
    assert '正在运行' in reply.text
    e, _, snap, send = engine(monkeypatch)
    send.side_effect = lambda key: setattr(snap, 'runtime', NS(phase='running'))
    reply = asyncio.run(e.handle('/启动', 'owner'))
    assert '已确认宿主开始任务' in reply.text
    send.assert_called_once()


def test_local_console_start_bypasses_qq_toggle_but_keeps_host_gate(monkeypatch):
    e, cfg, snap, send = engine(monkeypatch)
    cfg.ui.remote_start_enabled = False
    async def run():
        result = await e._remote_start('console', local=True)
        assert '暂未确认任务启动' in result.text
    asyncio.run(run())
    send.assert_called_once_with('Ctrl+Alt+F10')
    snap.runtime = NS(phase='running')
    e._last_start_at = 0
    error, _ = asyncio.run(e._start_gate('console', local=True))
    assert '正在运行' in error


def test_settings_api(temp_home):
    from maapetit_bot.web.app import WebConsole
    from maapetit_bot import settings
    store = settings.ConfigStore()
    kernel = NS(store=store, qq=None)
    web = WebConsole(kernel)
    routes = {(r.path, next(iter(r.methods or []), '')): r.endpoint for r in web.app.routes}
    get = routes['/api/settings', 'GET']
    post = routes['/api/settings', 'POST']
    async def run():
        assert not (await get())['remote_start_enabled']
        bad = await post({'remote_start_enabled': 'false'})
        assert bad.status_code == 400
        bad = await post({'remote_start_hotkey': 'Win+R'})
        assert bad.status_code == 400
        assert not (await get())['remote_start_enabled']
        # Partial updates must not rewrite or validate an untouched hotkey.
        store.config.ui.remote_start_hotkey = 'Legacy+Key'
        store.save(store.config)
        assert await post({'report_time': '06:15'}) == {'ok': True}
        assert store.config.ui.remote_start_hotkey == 'Legacy+Key'
        bad = await post({'remote_start_hotkey': 'Win+R'})
        assert bad.status_code == 400
        assert await post({'remote_start_enabled': True, 'remote_start_hotkey': 'alt+ctrl+f10'}) == {'ok': True}
        cfg = await get()
        assert cfg['remote_start_enabled'] and cfg['remote_start_hotkey'] == 'Ctrl+Alt+F10'
    asyncio.run(run())


@pytest.mark.parametrize('case', ['disabled', 'outsider', 'running', 'stale', 'offline', 'multiple', 'ledger', 'fuzzy'])
def test_start_rejected(monkeypatch, case):
    e, cfg, snap, send = engine(monkeypatch)
    owner, text = 'owner', '/启动'
    if case == 'disabled': cfg.ui.remote_start_enabled = False
    if case == 'outsider': owner = 'unknown'
    if case == 'running': snap.runtime = NS(phase='running')
    if case in ('stale', 'ledger'): snap.runtime = NS(phase='unknown')
    if case == 'stale': e.events.current = NS(pid=1)
    if case == 'offline': snap.host_alive = False
    if case == 'multiple': snap.host_pids = [1, 2]
    if case == 'ledger': e.history.ledger._scan = lambda raw: [('', {'status': 'running'})]
    if case == 'fuzzy': text = '启动任务'
    asyncio.run(e.handle(text, owner))
    send.assert_not_called()


def test_start_allows_idle_host_without_in_memory_terminal_event(monkeypatch):
    e, _, _, send = engine(monkeypatch)
    e.events.recent = lambda *a: []
    reply = asyncio.run(e.handle('/启动', 'owner'))
    send.assert_called_once_with('Ctrl+Alt+F10')
    assert '未确认' in reply.text
