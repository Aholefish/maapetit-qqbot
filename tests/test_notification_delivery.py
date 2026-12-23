import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from maapetit_bot.core.notifications import Notification, NotificationPolicy
from maapetit_bot.platform.image_policy import Attempt, deliver_image
from maapetit_bot.render import screenshot


def test_policy_switches_quiet_and_reservation():
    cfg = SimpleNamespace(alerts=SimpleNamespace(task_stopped=False))
    policy = NotificationPolicy()
    notice = Notification('stopped', 'round', 'stop:1', '停止', critical=True)
    assert policy.blocked(notice.kind, cfg, True, True, True) == '通知已关闭'
    cfg.alerts.task_stopped = True
    assert not policy.blocked(notice.kind, cfg, True, True, True)
    assert policy.blocked(notice.kind, cfg, False, True, False)
    assert policy.blocked('session_paused', cfg, True, False, True)
    assert policy.reserve(notice, 0) and not policy.reserve(notice, 0)
    policy.finish(notice, False, 10)
    assert policy.reserve(notice, 1)
    policy.finish(notice, True, 12)
    assert not policy.reserve(notice, 11)
    assert policy.reserve(notice, 12)


@pytest.mark.parametrize('outcome,count', [(Attempt.FAILED, 1), (Attempt.REJECTED_MEDIA, 2)])
def test_media_retry_only_on_rejection(outcome, count):
    attempt = AsyncMock(return_value=outcome)
    fallback = AsyncMock(return_value=b'screen')
    assert not asyncio.run(deliver_image(b'host', attempt, radiant=True, screen=False,
        fallback=fallback, allowed=lambda screen: True, log=Mock()))
    assert attempt.await_count == count and fallback.await_count == count - 1


def test_permission_revoked_during_fallback():
    enabled = True
    async def capture():
        nonlocal enabled
        enabled = False
        return b'private'
    attempt = AsyncMock(return_value=Attempt.REJECTED_MEDIA)
    assert not asyncio.run(deliver_image(b'host', attempt, radiant=True, screen=False,
        fallback=capture, allowed=lambda screen: not screen or enabled, log=Mock()))
    attempt.assert_awaited_once_with(b'host', False)


def test_still_oversized_never_uploaded(monkeypatch):
    monkeypatch.setattr(screenshot, 'DIRECT_LIMIT', 3)
    monkeypatch.setattr(screenshot, 'for_upload', lambda data, **kw: data)
    attempt = AsyncMock()
    assert not asyncio.run(deliver_image(b'large', attempt, radiant=False, screen=False,
        fallback=None, allowed=lambda screen: True, log=Mock()))
    attempt.assert_not_awaited()


def test_concurrent_send_cancel_and_retry(monkeypatch):
    from datetime import datetime
    from maapetit_bot import settings, util
    from maapetit_bot.core.alerts import AlertEngine
    from maapetit_bot.core.notifications import DeliveryResult

    monkeypatch.setattr(util, 'now_local', lambda: datetime(2026, 12, 23, 12))
    cfg = settings.Config()
    cfg.alerts.quiet_enabled = False

    async def replay():
        started = asyncio.Event()
        async def wait(*args):
            started.set()
            await asyncio.Event().wait()
        engine = AlertEngine(None, None, None, None, lambda: cfg, send=wait)
        async def send():
            return await engine._send('暂停', None, 'session_paused', 'p:1', False, session_key='round')
        task = asyncio.create_task(send())
        await started.wait()
        assert not await send()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        engine.send = AsyncMock(return_value=DeliveryResult(True, True))
        assert await send()
        record = engine.recent()[0]
        assert record['session'] == 'round' and record['api_accepted'] is True
        assert record['device_received'] is None
        assert not await send()
        engine.send.assert_awaited_once()
    asyncio.run(replay())
