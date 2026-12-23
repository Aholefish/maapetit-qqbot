"""正式云朵蓝图片、定时通知和手动状态的组合验证。"""
import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image
from maapetit_bot import settings, util
from maapetit_bot.core.engine import CommandEngine
from maapetit_bot.core.state import RoundStats
from maapetit_bot.core.shots import ShotResult
from maapetit_bot.render import charts, fishing_card
from test_alerts import _engine


def _round():
    return RoundStats(active=True, label='海岸钓鱼', elapsed_seconds=600, catches=12, casts=15,
                      gold=4, purple=3, fish=[('月亮鱼', 4), ('赤魟', 3), ('沙丁鱼', 5)],
                      fish_meta={'月亮鱼': {'rarity': 'gold'}, '赤魟': {'rarity': 'purple'}},
                      radiant_fish={'月亮鱼': 2, '赤魟': 1, '沙丁鱼': 3}, radiant=6)


def test_quality_matches_species(monkeypatch):
    from maapetit_bot.sources.stats import quality_counts
    from maapetit_bot.render import cards
    for catches, raw_gold, raw_purple, expected in [
        (18829, 176, 3443, (167, 3412, 15045, 205)),
        (342, 5, 62, (1, 61, 258, 22)),
        (1859, 17, 330, (16, 330, 1462, 51)),
    ]:
        s = _round()
        s.catches, s.casts, s.gold, s.purple = catches, catches + 10, raw_gold, raw_purple
        s.fish = list(zip(('月亮鱼', '赤魟', '沙丁鱼'), expected[:3]))
        s.radiant, s.radiant_fish = 1, {'沙丁鱼': 1}
        assert quality_counts(s) == expected
        assert f'金 {expected[0]} / 紫 {expected[1]}' in cards.round_text(s)
        with patch.object(fishing_card, '_quality') as quality:
            fishing_card.render_round(s)
            assert quality.call_args.args[2] == expected
        assert s.gold == raw_gold


def test_blue_and_radiant(monkeypatch):
    rows = []
    original = charts.Card.text
    def watch(self, x, y, value, size=28, color=charts.FG, *args, **kw):
        rows.append((value, size, color))
        return original(self, x, y, value, size, color, *args, **kw)
    monkeypatch.setattr(charts.Card, 'text', watch)
    fishing_card.render_round(_round())
    assert [v for v, n, c in rows if n == 47 and c == '#376EB6'] == ['12','15','80.0%','72.0']
    assert [v for v,n,c in rows if c == charts.RAINBOW and n <= 22] == ['焕彩 ×2','焕彩 ×1','焕彩 ×3']
    assert not any('【' in str(v) for v,_,_ in rows)


def test_live_round_details_and_screen(tmp_path, monkeypatch):
    from test_ledger import _write_ledger
    from maapetit_bot.sources import LedgerSource, SourceHub
    from maapetit_bot.core.state import LiveState
    day = util.stat_day()
    _write_ledger(tmp_path, day, running=True)
    ledger = LedgerSource(SourceHub(str(tmp_path)))
    session = ledger.current_session()
    state = LiveState.__new__(LiveState)
    state.history = SimpleNamespace(ledger=ledger)
    current = SimpleNamespace(action=session.action, started_at=session.started_at, last_message='')
    state.snapshot = lambda *args: SimpleNamespace(current=current, current_label='海岸钓鱼', elapsed_seconds=1800,
                                                   host_status=SimpleNamespace(phase='running'))
    stats = state.round_stats()
    assert stats.fish == [('沙丁鱼', 6), ('赤魟', 3), ('月亮鱼', 1)]
    assert stats.radiant_fish == {'赤魟': 1}
    cfg = settings.Config()
    cfg.ui.screenshot_enabled = True
    frame = BytesIO()
    Image.new('RGB', (320, 180), '#ff0022').save(frame, 'JPEG')
    shots = SimpleNamespace(capture=AsyncMock(return_value=ShotResult(True, frame.getvalue(), source='screen')))
    engine = CommandEngine(None, None, None, None, None, state.history, state, shots, lambda: cfg)
    rows = []
    original = charts.Card.text
    def watch(self, x, y, value, *args, **kwargs):
        rows.append(str(value))
        return original(self, x, y, value, *args, **kwargs)
    monkeypatch.setattr(charts.Card, 'text', watch)
    def query(command='/本轮'):
        rows.clear()
        reply = asyncio.run(engine.handle(command))
        assert len(reply.images) == 1, reply.text
        assert all(name in ''.join(rows) for name, _ in stats.fish)
        return Image.open(BytesIO(reply.images[0]))
    live = query()
    shots.capture.assert_awaited_once_with(fresh=True)
    assert live.getpixel((540, live.height - 230))[1] < 20
    shots.capture.return_value = ShotResult(True, frame.getvalue(), source='onerror')
    plain = query()
    assert plain.height < live.height
    shots.capture.side_effect = OSError('capture failed')
    assert query().height == plain.height
    shots.capture.reset_mock()
    cfg.ui.screenshot_enabled = False
    assert query().height == plain.height
    shots.capture.assert_not_awaited()
    other = tmp_path / 'finished'
    _write_ledger(other, day)
    state.history.ledger = LedgerSource(SourceHub(str(other)))
    query('/上轮')
    assert [(f.name, f.count) for f in sorted(state.history.ledger.last_session().fish, key=lambda f: -f.count)] == stats.fish


def test_periodic_and_status(tmp_path, monkeypatch):
    cfg = settings.Config()
    assert (cfg.ui.report_time, cfg.alerts.quiet_start, cfg.alerts.quiet_end) == ('06:00','01:00','05:40')
    cfg.alerts.quiet_start = cfg.alerts.quiet_end = '00:00'
    cfg.alerts.periodic_enabled = cfg.alerts.status_screenshot = cfg.ui.screenshot_enabled = True
    cfg.alerts.periodic_minutes = 1
    alerts, sender, _ = _engine(tmp_path, cfg)
    frame = BytesIO()
    Image.new('RGB',(320,180),'#ff0022').save(frame,'JPEG')
    shots = SimpleNamespace(capture=AsyncMock(return_value=ShotResult(True,frame.getvalue(),source='screen')))
    snap = SimpleNamespace(current=SimpleNamespace(action='MaaPetit_CoastalFishing',started_at=util.now_local()))
    monkeypatch.setattr(alerts.state,'snapshot',lambda **kw: snap)
    monkeypatch.setattr(alerts.state,'round_stats',_round)
    monkeypatch.setattr('maapetit_bot.render.cards.status_card',lambda s:'当前任务')
    engine = CommandEngine.__new__(CommandEngine)
    engine.state, engine.history, engine.config, engine.shots = alerts.state, alerts.history, lambda: cfg, shots
    alerts.shots, alerts.round_reply = shots, engine._fishing_round
    async def run():
        with patch('maapetit_bot.core.alerts.time') as clock:
            for tick in (1000,1059,1060,1061,1120):
                clock.monotonic.return_value = tick
                await alerts._tick_periodic(snap)
            assert len(sender.messages) == 2
            plain = Image.open(BytesIO(engine._fishing_round().images[0]))
            for text, images in sender.messages:
                assert len(images)==1 and text==engine._fishing_round().text
                assert '本轮新增' not in text
                assert '焕彩 6 条：月亮鱼 2、赤魟 1、沙丁鱼 3' in text
                assert '本轮新增' not in engine._render_round(_round(), None).text
                im = Image.open(BytesIO(images[0]))
                assert im.height == plain.height+531+116+19
                assert im.getpixel((540, im.height-230))[0] > 245
            assert (await engine._status()).images == [frame.getvalue()]
            shots.capture.return_value = ShotResult(True,b'old',source='onerror')
            assert not (await engine._status()).images
            clock.monotonic.return_value = 1180
            await alerts._tick_periodic(snap)
            assert Image.open(BytesIO(sender.messages[-1][1][0])).height == plain.height
            cfg.ui.screenshot_enabled = False
            shots.capture.reset_mock()
            clock.monotonic.return_value = 1240
            await alerts._tick_periodic(snap)
            assert len(sender.messages)==4 and not (await engine._status()).images
            assert Image.open(BytesIO(sender.messages[-1][1][0])).height == plain.height
            shots.capture.assert_not_awaited()
    asyncio.run(run())
