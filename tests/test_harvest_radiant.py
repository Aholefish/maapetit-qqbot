import asyncio
import base64
import io
import json
import os
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from PIL import Image
from maapetit_bot.core.alerts import AlertEngine
from maapetit_bot.core.engine import CommandEngine
from maapetit_bot.core.router import route
from maapetit_bot.platform.qq import QQService
from maapetit_bot.render.harvest_card import render_harvest, Card
from maapetit_bot.settings import Config, ConfigStore
from maapetit_bot.sources import SourceHub, EventStream
from maapetit_bot.sources.events import Event, radiant_filename
from maapetit_bot.sources.ledger import LedgerSource
from maapetit_bot.sources.harvest import read_totals, HarvestError
from maapetit_bot.sources.radiant_shots import RadiantScreenshotLocator


def png(color='blue'):
    out = io.BytesIO()
    Image.new('RGB', (16, 16), color).save(out, 'PNG')
    return out.getvalue()


def make_ledger(root, account):
    rel = 'default.json' if account == 'default' else 'CN/123.json'
    for scope in ('fishing_stats', 'harvest_stats'):
        path = root/'config'/scope/rel
        path.parent.mkdir(parents=True, exist_ok=True)
        data = dict(scope=scope, account_key=account, schema_version=1, updated_at='2026-12-18T07:00:00', days={}, totals={})
        if scope == 'harvest_stats':
            data['kinds'] = {kind: dict(days='ignored', totals=dict(total_catches=7, species={'蜜罐蚁': {'count': 3}})) for kind in ('shore','insect')}
        path.write_text(json.dumps(data))
        path.with_suffix('.migration.json').write_text('{}')
    return LedgerSource(SourceHub(str(root))), path, data


@pytest.mark.parametrize('cmd,kind', [('/赶海','shore'),('／捕虫','insect')])
@pytest.mark.parametrize('account', ['default','CN:123'])
def test_image_only(tmp_path, cmd, kind, account):
    ledger, path, data = make_ledger(tmp_path, account)
    assert read_totals(ledger, kind)['total_catches'] == 7
    data['kinds'][kind]['days'] = {'today': {'total_catches':999}}
    path.write_text(json.dumps(data))
    cfg = Config()
    cfg.ui.screenshot_enabled = False
    eng = CommandEngine(ledger.hub, None, None, None, None, NS(ledger=ledger), None, None, lambda: cfg)
    reply = asyncio.run(eng.handle(cmd))
    assert reply.intent == 'harvest_'+kind and reply.text == '' and len(reply.images) == 1
    assert Image.open(io.BytesIO(reply.images[0])).format == 'PNG'
    assert eng.preview(cmd)['images'] == 1
    qq = QQService.__new__(QQService)
    qq.handle_text, qq._reply = AsyncMock(return_value=reply), AsyncMock()
    qq._tokens, qq._send_images = True, AsyncMock()
    asyncio.run(qq._dispatch('a', cmd, NS(id='m')))
    qq._reply.assert_not_called()
    qq._send_images.assert_awaited_once_with('a',reply.images,msg_id='m',start_seq=1)


@pytest.mark.parametrize('cmd,keyword', [
    ('赶海', '赶海'), ('捕虫', '捕虫'), ('赶海统计', '赶海'), ('/赶海 1', '赶海'),
    ('看看捕虫记录', '捕虫'), ('/捕虫今日', '捕虫'), ('看看赶海', '赶海'),
    ('捕虫和赶海', '捕虫'), ('赶海和捕虫', '赶海'),
])
def test_harvest_keyword(cmd, keyword):
    result = route(cmd)
    assert result.matched == keyword
    assert result.intent == {'赶海': 'harvest_shore', '捕虫': 'harvest_insect'}[keyword]


@pytest.mark.parametrize('cmd', ['/捕 虫', '抓虫', '/收获统计'])
def test_unrelated(cmd):
    assert route(cmd).intent == 'help' and route(cmd).confidence == 0


@pytest.mark.parametrize('bad', [dict(scope='other'),dict(schema_version=2),dict(account_key='CN:999'),dict(updated_at='bad'),dict(kinds=[])])
def test_bad_ledger(tmp_path,bad):
    ledger, path, data = make_ledger(tmp_path,'CN:123')
    data.update(bad)
    path.write_text(json.dumps(data))
    with pytest.raises(HarvestError, match='暂不可用'):
        read_totals(ledger,'shore')


def test_retry_and_empty(tmp_path):
    ledger, path, data = make_ledger(tmp_path,'default')
    ledger.harvest_doc = Mock(side_effect=[PermissionError(), data, None, {'schema_version':1, 'kinds':{}}])
    assert read_totals(ledger,'shore')['total_catches'] == 7
    with pytest.raises(HarvestError, match='活动账号'):
        read_totals(ledger,'shore')
    with pytest.raises(HarvestError, match='暂无捕虫'):
        read_totals(ledger,'insect')


def test_long_card(monkeypatch):
    texts = []
    original = Card.text
    def record(self,x,y,value,*args,**kwargs):
        texts.append(str(value))
        original(self,x,y,value,*args,**kwargs)
    monkeypatch.setattr(Card,'text',record)
    totals = dict(total_catches=2000,total_purple_catches=3,total_gold_rarity_catches=4,total_unidentified_catches=1)
    small = Image.open(io.BytesIO(render_harvest('shore',totals)))
    totals['species'] = {'长名字'*8+str(i):{'count':i+1} for i in range(63)}
    data = render_harvest('insect',totals)
    large = Image.open(io.BytesIO(data))
    assert large.width == 1080 and large.height > small.height and len(data) < 2*1024**2
    assert {'暂无记录','焕彩  未记录','新收录  未记录','其余 3 种','捕虫总账','赶海总账','累计收获'} <= set(texts)
    assert not {'累计场次', '活跃天数', '最佳时速'}.intersection(texts)


def setup_alert(root):
    cfg = Config()
    cfg.alerts.radiant_screenshot_wait_ms = 500
    stream = EventStream(SourceHub(str(root)))
    event = Event(datetime.fromisoformat('2026-12-20T09:30:00+08:00'), 22, '', '第 247 竿触发新图鉴/渔获气泡「赤魟」【焕彩】（红线控线 4 次）。',kind='radiant')
    folder = root/'config'/'fishing_screenshots'
    folder.mkdir(parents=True)
    shots = NS(capture=AsyncMock(return_value=NS(ok=True,source='screen',jpeg=b'screen')))
    engine = AlertEngine(NS(hostcfg=NS(load=lambda:None)), stream,None,None,lambda:cfg,AsyncMock(return_value=True),shots)
    return cfg,engine,event,folder


def test_prefer_log(tmp_path):
    cfg, engine, ev, folder = setup_alert(tmp_path)
    (folder/'chosen.png').write_bytes(png())
    os.utime(folder/'chosen.png',(1,1))
    (folder/'second.png').write_bytes(png('red'))
    os.utime(folder/'second.png', (ev.at.timestamp(), ev.at.timestamp()))
    engine.events.ring.append(Event(ev.at,22,'','已保存焕彩截图：chosen.png'))
    engine.events.ring.append(Event(ev.at,23,'','已保存焕彩截图：second.png'))
    asyncio.run(engine.handle_new_events([ev,ev]))
    engine.send.assert_awaited_once()
    text, images = engine.send.call_args.args
    assert not text and len(images) == 1
    card = Image.open(io.BytesIO(images[0]))
    assert card.size == (1080, 1024) and card.getpixel((540, 588)) == (0, 0, 255)
    ev.message = ev.message.replace('247','248')
    asyncio.run(engine.handle_new_events([ev]))
    assert Image.open(io.BytesIO(engine.send.call_args.args[1][0])).getpixel((540, 588)) == (255, 0, 0)
    engine.shots.capture.assert_not_called()


@pytest.mark.parametrize('name', ['../evil.png','a/b.png','a\\b.png','foo.jpg','a:foo.png'])
def test_no_traversal(name):
    assert not radiant_filename('已保存焕彩截图：'+name)


def test_delayed_png(tmp_path):
    cfg, engine, ev, folder = setup_alert(tmp_path)
    file = folder/(ev.at.astimezone().strftime('%Y%m%d-%H%M%S-%f')+'-7229db9b.png')
    async def run():
        task = asyncio.create_task(RadiantScreenshotLocator().locate(engine.events,ev,cfg.alerts))
        await asyncio.sleep(.05)
        file.write_bytes(png())
        os.utime(file,(1,1))
        assert await task == png()
    asyncio.run(run())


@pytest.mark.parametrize('host,screen,fail', [(True,True,False),(False,True,False),(True,False,False),(False,True,True)])
def test_fallback(tmp_path,host,screen,fail):
    cfg,engine,ev,folder = setup_alert(tmp_path)
    cfg.alerts.radiant_use_host_screenshot = host
    cfg.ui.screenshot_enabled = screen
    (folder/'bad.png').write_bytes(b'bad' if host else png())
    if fail:
        engine.shots.capture.side_effect = OSError()
    asyncio.run(engine.handle_new_events([ev]))
    assert engine.send.call_args.args[1] is None
    assert '赤魟' in engine.send.call_args.args[0]
    engine.shots.capture.assert_not_called()


@pytest.mark.parametrize('failure,enabled,expected', [
    ('upload', True, 1), ('upload', False, 1), ('delivery', True, 0), ('', True, 0),
    ('disabled_before_capture', True, 1), ('disabled_during_upload', True, 1),
])
def test_radiant_upload_fallback(tmp_path, failure, enabled, expected):
    cfg, engine, ev, folder = setup_alert(tmp_path)
    cfg.ui.screenshot_enabled = enabled
    cfg.whitelist = ['openid:a']
    (folder/'chosen.png').write_bytes(png())
    engine.events.ring.append(Event(ev.at,22,'','已保存焕彩截图：chosen.png'))
    qq = QQService.__new__(QQService)
    qq.config, qq.log, qq._openids_seen = lambda: cfg, Mock(), set()
    qq.status, qq._tokens = NS(mode='botpy', sent=0), NS(get=AsyncMock(return_value='test'))
    qq._active_send = AsyncMock(return_value=True)
    uploads = []
    def post(url, **kw):
        if url.endswith('/files'):
            uploads.append(base64.b64decode(json.loads(kw['data'])['file_data']))
            if len(uploads) == 1 and failure in ('upload', 'disabled_before_capture', 'disabled_during_upload'):
                if failure == 'disabled_before_capture':
                    cfg.ui.screenshot_enabled = False
                raise asyncio.TimeoutError()
            if failure == 'disabled_during_upload':
                cfg.ui.screenshot_enabled = False
        elif failure == 'delivery':
            raise asyncio.TimeoutError()
        ctx = MagicMock()
        ctx.__aenter__.return_value = NS(status=200, text=AsyncMock(return_value='{"file_info":"ok"}'))
        return ctx
    qq._session = NS(closed=False, post=post)
    engine.radiant_sender = qq.broadcast
    asyncio.run(engine.handle_new_events([ev, ev]))
    assert len(uploads) == 1
    assert Image.open(io.BytesIO(uploads[0])).size == (1080, 1024)
    engine.shots.capture.assert_not_called()
    assert qq._active_send.await_count == expected
    if expected:
        assert '赤魟' in qq._active_send.call_args.args[1]
    assert qq.status.sent == int(not failure)
    assert engine.history_records[0].status == ('发送失败' if failure == 'delivery' else '发送成功')


def test_upload_budget_preserves_bytes():
    from maapetit_bot.render.screenshot import DIRECT_LIMIT, for_upload
    for size in (512 * 1024, 512 * 1024 + 1, DIRECT_LIMIT):
        data = png().ljust(size, b'\x00')
        assert for_upload(data) is data
        assert len(base64.b64encode(data)) + 128 < 5_000_000
        assert for_upload(data, radiant=True) is data
    oversized = data + b'x'
    for radiant in (False, True):
        result = for_upload(oversized, radiant=radiant)
        assert result.startswith(b'\xff\xd8') and len(result) <= DIRECT_LIMIT


def test_radiant_text_once():
    cfg = Config()
    cfg.whitelist = ['openid:a']
    qq = NS(config=lambda:cfg,_openids_seen=set(),_tokens=True,status=NS(mode='botpy'),log=Mock(),
            _active_send=AsyncMock(return_value=True),_upload_and_send=AsyncMock(return_value=False))
    assert not asyncio.run(QQService.broadcast(qq,'test',[png()],radiant=True))
    qq._active_send.assert_not_awaited()


@pytest.mark.parametrize('custom', [True, False])
def test_radiant_directory_priority(tmp_path, custom):
    cfg, engine, ev, old = setup_alert(tmp_path)
    cfg.alerts.radiant_screenshot_dir = 'custom' if custom else ''
    for folder, color in [(old, 'red'), (tmp_path/'screenshots'/'fishing', 'green'), (tmp_path/'custom', 'blue')]:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder/'catch.png'
        path.write_bytes(png(color))
        os.utime(path, (ev.at.timestamp(),)*2)
    loc = engine.radiant_locator
    assert asyncio.run(loc.locate(engine.events, ev, cfg.alerts)) == png('blue' if custom else 'green')
    assert 'catch.png' in loc.detail


def test_ambiguous_radiant_only_text(tmp_path):
    cfg, engine, ev, folder = setup_alert(tmp_path)
    for name in ('a.png','b.png'):
        path = folder/name
        path.write_bytes(png())
        os.utime(path, (ev.at.timestamp(),)*2)
    asyncio.run(engine.handle_new_events([ev]))
    assert engine.send.call_args.args[1] is None
    assert '无法唯一匹配' in engine.history_records[0].detail
    engine.shots.capture.assert_not_called()


def test_pond_prediction_keeps_session(tmp_path):
    from maapetit_bot.sources.events import classify
    from maapetit_bot import util
    from test_alerts import _engine
    engine, sender, stream = _engine(tmp_path, Config())
    action = 'MaaPetit_InlandLakeFishing'
    at = util.now_local()
    stream._ingest(Event(at, 1, action, '开始鱼塘自动钓鱼', kind='session_start'))
    session = stream.current
    for offset in ('0.0,0.0', '1.0,-2.0'):
        text = f'鱼塘巡逻预判：镜头位移无法确认，水域检查后提前量 ({offset})px。'
        severity, kind = classify(action, text)
        assert (severity, kind) == ('info', 'progress')
        event = Event(at, 1, action, text, severity=severity, kind=kind)
        stream._ingest(event)
        asyncio.run(engine.handle_new_events([event]))
        assert not sender.messages and stream.current is session and session is not None
    assert classify(action, text + '动作返回失败') == ('critical', 'failure')
    assert classify(action, '无法连接游戏窗口') == ('critical', 'failure')


@pytest.mark.parametrize('oversize, failure', [(True, ''), (False, 'reject'), (False, 'timeout'),
                                              (True, 'timeout'), (True, 'persistent'), (False, 'send')])
def test_original_upload(monkeypatch,oversize, failure):
    from maapetit_bot.platform import qq
    uploads, messages = [], []
    def post(url,headers,json=None,data=None):
        if data is not None:
            json = __import__('json').loads(data)
        response = MagicMock()
        response.status = 200
        if url.endswith('/files'):
            uploads.append(base64.b64decode(json['file_data']))
            assert json['file_name'] == ('image.jpg' if oversize else 'image.png')
            assert len(data) < 5_000_000
            if failure == 'persistent' or (failure == 'timeout' and len(uploads) == 1):
                raise asyncio.TimeoutError()
            if failure == 'reject' and len(uploads) == 1:
                response.status = 415
        else:
            messages.append(json)
            if failure == 'send':
                raise asyncio.TimeoutError()
        response.text = AsyncMock(return_value='{"file_info":"ok"}')
        ctx = MagicMock()
        ctx.__aenter__.return_value = response
        return ctx
    session = MagicMock()
    session.post = post
    session.closed = False
    monkeypatch.setattr(qq.aiohttp,'ClientSession',Mock(return_value=session))
    service = object.__new__(QQService)
    service._session = None
    service._tokens = NS(get=AsyncMock(return_value='test'))
    service.status = NS(mode='botpy',sent=0)
    service._allowed_for_active = lambda x:True
    service.log = Mock()
    original = png() + bytes(5 * 1024 * 1024 if oversize else 0)
    from maapetit_bot.render import screenshot
    original_for_upload = screenshot.for_upload
    conversion_calls = []

    def counted_for_upload(data, *, radiant=False):
        conversion_calls.append((len(data), radiant))
        return original_for_upload(data, radiant=radiant)

    monkeypatch.setattr(screenshot, 'for_upload', counted_for_upload)
    result = asyncio.run(service._upload_and_send('a', original, radiant=True))
    assert result == (failure == '')
    assert len(messages) == int(failure in ('', 'send'))
    assert len(uploads) == 1
    if oversize:
        assert uploads[0].startswith(b'\xff\xd8') and len(uploads[0]) < 3_740_000
        assert conversion_calls == [(len(original), True)]
    else:
        assert uploads[0] == original
        assert conversion_calls == []
    qq.aiohttp.ClientSession.assert_called_once()


def test_settings(temp_home):
    from maapetit_bot.web.app import WebConsole
    web = WebConsole(NS(store=ConfigStore(),qq=None))
    routes = {next(iter(r.methods)):r.endpoint for r in web.app.routes if r.path == '/api/settings'}
    assert Config.from_dict({}).alerts.radiant_screenshot_wait_ms == 3000
    async def run():
        post = routes['POST']
        for key,value in [('radiant_screenshot_wait_ms',True),('radiant_use_host_screenshot',1),('radiant_screenshot_dir','x'*513)]:
            assert (await post({key:value})).status_code == 400
        await post(dict(radiant_screenshot_wait_ms=50,radiant_use_host_screenshot=False,radiant_screenshot_dir='shots'))
        s = await routes['GET']()
        assert s['radiant_screenshot_wait_ms'] == 500 and not s['radiant_use_host_screenshot'] and s['radiant_screenshot_dir']=='shots'
    asyncio.run(run())
