import asyncio
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, AsyncMock

import pytest

from maapetit_bot import __version__
from maapetit_bot.core.updates import select_release, version_key, UpdateChecker, history
from maapetit_bot.settings import Config, ConfigStore
from maapetit_bot.web.app import WebConsole

ROWS = [
    dict(tag_name='v1.1.0', body='stable notes'),
    dict(tag_name='1.1.1-beta3', prerelease=True, body='beta notes'),
    dict(tag_name='1.2.0-beta1', prerelease=True, draft=True, body='draft'),
    dict(tag_name='junk'),
]


@pytest.mark.parametrize('current', ['1.1.1-beta4','1.1.0'])
@pytest.mark.parametrize('channel,latest,notes', [('stable','v1.1.0','stable notes'),('beta','1.1.1-beta3','beta notes')])
def test_channel_selection(current, channel, latest, notes):
    result = select_release(ROWS, current, channel)
    assert result['latest'] == latest and result['notes'] == notes
    assert result['available'] == (version_key(latest) > version_key(current))


def test_order_and_empty():
    assert version_key('1.1.1beta1') < version_key('1.1.1-beta10') < version_key('1.1.1-rc1') < version_key('v1.1.1')
    assert not select_release(ROWS[1:],'1.1.1','stable')['available']
    assert select_release(ROWS+[dict(tag_name='1.1.1',body='release')], '1.1.1-beta4','beta')['latest']=='1.1.1'
    assert not version_key('1.1.1/<script>')
    assert not select_release([dict(tag_name='9.0.0', prerelease=True)],'1.1.0','stable')['available']


def test_cached_channel_switch(monkeypatch):
    from maapetit_bot.core import updates
    client = MagicMock()
    response = NS(status=200,json=AsyncMock(return_value=ROWS))
    context = MagicMock()
    context.__aenter__.return_value = response
    session = NS(get=MagicMock(return_value=context))
    client.__aenter__.return_value = session
    monkeypatch.setattr(updates.aiohttp,'ClientSession',lambda **kwargs:client)
    async def run():
        checker = UpdateChecker()
        assert (await checker.check(channel='stable'))['latest']=='v1.1.0'
        assert (await checker.check(True,'beta'))['latest']=='1.1.1-beta3'
        assert session.get.call_count==1
    asyncio.run(run())


def test_channel_api_persistence(temp_home):
    store = ConfigStore()
    web = WebConsole(NS(store=store))
    endpoints = {(r.path,next(iter(r.methods or []),'')):r.endpoint for r in web.app.routes}
    get = endpoints['/api/updates','GET']
    post = endpoints['/api/updates/channel','POST']
    async def run():
        default_channel = 'beta' if version_key(__version__)[3] < 3 else 'stable'
        assert (await get())['channel'] == default_channel
        assert (await post({'channel':['stable']})).status_code==400
        assert (await post({'channel':'bad'})).status_code==400
        await post({'channel':'stable'})
        assert (await get())['channel']=='stable'
        assert ConfigStore().load().ui.update_channel=='stable'
        await post({'channel':'beta'})
        assert (await get())['channel']=='beta'
    asyncio.run(run())
    assert Config.from_dict(Config().to_dict()).ui.update_channel=='auto'
    assert any(item['version']==__version__ for item in history())
