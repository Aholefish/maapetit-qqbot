"""D3 数据与制图。日志只能用于事件，不能补统计。"""
import json
from io import BytesIO

from PIL import Image
from maapetit_bot.render import charts
from datetime import datetime, timedelta
from copy import deepcopy

from maapetit_bot import util
from maapetit_bot.core import state as state_mod
from maapetit_bot.core.state import LiveState
from maapetit_bot.render import cards, fishing_card
from maapetit_bot.sources import EventStream, HistoryIndex, HostConfigSource, PerfSource, SourceHub, StatsSource
from maapetit_bot.sources.events import SessionState, parse_session_summary, task_category
from maapetit_bot.sources.stats import FishingStats
from test_ledger import _write_ledger


def test_assist_in_reports_not_task_rounds(tmp_path, monkeypatch):
    fixed = datetime(2026, 12, 24, 12).astimezone()
    monkeypatch.setattr(util, 'now_local', lambda: fixed)
    path, raw, bucket, index = setup_book(tmp_path)
    row = dict(bucket['sessions'][0], mode='assist', casts=3, catches=5, radiant_catches=0,
               radiant_fish={}, fish={'草鱼': 5}, updated_at=fixed.isoformat())
    bucket['sessions'].append(row)
    bucket['summary'].update(casts=13, catches=15, sessions=2)
    raw['totals'].update(total_catches=15, total_casts=13)
    bucket['fish']['草鱼'] = 5
    path.write_text(json.dumps(raw), encoding='utf8')
    assert index.ledger.last_session().mode == 'coastal'
    day = index.fishing_day(raw=raw)
    assert day.catches == 15 and day.fish['草鱼']['count'] == 5
    assert day.as_dict()['modes'][1]['hit_rate'] is None
    assert day.as_dict()['sessions'][-1]['hit_rate'] is None
    assert day.hit_rate is None
    totals = index.ledger.stats(raw=raw)
    modes = index.mode_catches(raw)
    assert totals.catches == 15 and modes == [('海岸巡逻自动钓鱼', 10), ('常驻辅助', 5)]
    from unittest.mock import patch
    with patch.object(fishing_card, '_table', wraps=fishing_card._table) as table:
        assert fishing_card.render_fishing_day(day)
        assert table.call_args_list[0].args[-1][1][-2:] == (5, '—')
        assert fishing_card.render_fishing_total(totals, modes=modes)
        assert table.call_args.args[-1][1][:2] == ('常驻辅助', 5)
    for mode in ['assist', 'future', None]:
        row.update(status='running', mode=mode)
        assert not list(index.ledger.running_rounds(raw))
        assert index.ledger._session(row).action != 'MaaPetit_CoastalFishing'


def test_long_harvest_keeps_all_rows_and_footer(monkeypatch):
    seen = {}
    original = charts.Card.text

    def capture(card, x, y, value, *args, **kwargs):
        seen[str(value)] = y
        return original(card, x, y, value, *args, **kwargs)

    monkeypatch.setattr(charts.Card, 'text', capture)
    fish = [('超长名称的深海鱼种用于检查独占一行', 12345678)] + [(f'鱼种{i}', 2) for i in range(101)]
    stats = state_mod.RoundStats(active=True, catches=12345880, casts=12345890, fish=fish,
                                 radiant_fish={f'鱼种{i}': 1 for i in range(9)})
    with Image.open(BytesIO(fishing_card.render_round(stats))) as image:
        image.load()
        assert image.width == 1080
        assert all(name in seen for name, _ in fish)
        assert '×12,345,678' in seen
        assert seen['鱼种100'] < seen['MaaPetit  /  钓鱼统计'] < image.height - 20
        assert '焕彩' in seen and '共 9 条   ·   已计入原品质' in seen
        assert '焕彩 ×1' in seen and not any('【焕彩' in name for name in seen)


def test_weekly_gaps_and_empty_images():
    assert not charts._adjacent('2026-12-10', '2026-12-12')
    days = [dict(day='2026-12-10', catches=0), dict(day='2026-12-12', catches=5, per_hour=3.4)]
    for png in (charts.render_trend(days), charts.render_trend([]),
                fishing_card.render_round(state_mod.RoundStats(active=True))):
        with Image.open(BytesIO(png)) as image:
            image.load()
            assert image.width == 1080 and image.height > 300


def setup_book(root, running=False):
    today = util.stat_day()
    _write_ledger(root, today, running=running)
    path = root / 'config/fishing_stats/CN/1.json'
    raw = json.loads(path.read_text(encoding='utf8'))
    hub = SourceHub(str(root))
    return path, raw, raw['days'][today.isoformat()], HistoryIndex(hub, PerfSource(hub))


def save(path, raw):
    path.write_text(json.dumps(raw), encoding='utf8')


def test_parse_unidentified():
    now = util.now_local()
    summary = '海岸巡逻自动钓鱼已停止：共抛竿 50 次，完成收竿 48 次；渔获统计：沙丁鱼 ×30、月亮鱼[金] ×1（未识别名称 ×3）。'
    record = parse_session_summary('MaaPetit_CoastalFishing', summary, now, now)
    assert record.unidentified == 3 and record.catches == 34


def test_fishing_day_aggregates_modes(tmp_path):
    path, raw, bucket, index = setup_book(tmp_path)
    for item in (bucket['summary'], bucket['sessions'][0]):
        item.update(catches=51, casts=60, gold_rarity_catches=2, purple_catches=5, unidentified_catches=4)
    bucket['fish'] = bucket['sessions'][0]['fish'] = {'沙丁鱼':40, '月亮鱼':2, '赤魟':5}
    save(path, raw)
    day = index.fishing_day()
    assert (day.catches, day.casts, day.gold, day.purple, day.unidentified) == (51, 60, 2, 5, 4)
    assert len(day.sessions) == 1 and day.modes[0].catches == 51
    assert 80 < day.hit_rate < 90 and day.top_fish()[0][0] == '沙丁鱼'
    assert day.rare_fish('gold')[0] == ('月亮鱼', 2)


def test_daily_and_round_text_omits_common_fish_and_keeps_only_radiant(tmp_path):
    day = setup_book(tmp_path)[-1].fishing_day()
    text = cards.daily_fishing_text(day)
    assert '今日 ·' in text and '上鱼 10' in text
    assert '沙丁鱼' not in text and '前五' not in text
    day.fish['赤魟']['radiant'] = 1
    text = cards.daily_fishing_text(day)
    assert '✦ 焕彩 1 条：赤魟 1' in text

    stats = state_mod.RoundStats(
        active=True, label='海岸巡逻自动钓鱼', elapsed_seconds=1800,
        catches=10, casts=12, fish=[('沙丁鱼', 8), ('赤魟', 2)],
    )
    assert '沙丁鱼' not in cards.round_text(stats)
    stats.radiant = 1
    stats.radiant_fish = {'赤魟': 1}
    assert '✦ 焕彩 1 条：赤魟 1' in cards.round_text(stats)


def test_render_cards(tmp_path):
    day = setup_book(tmp_path)[-1].fishing_day()
    png = fishing_card.render_fishing_day(day, [dict(day=day.day.isoformat(), catches=10)])
    assert png.startswith(b'\x89PNG') and len(png) > 10000
    stats = state_mod.RoundStats(active=True, label='海岸巡逻自动钓鱼', started_at=util.now_local(),
                                 elapsed_seconds=1800, catches=12, casts=14, gold=1, purple=3,
                                 fish=[('沙丁鱼',8),('赤魟',3),('月亮鱼',1)])
    assert fishing_card.render_round(stats).startswith(b'\x89PNG')
    assert '本轮' in cards.round_text(stats) and '沙丁鱼' not in cards.round_text(stats)


def test_rarity_split_keeps_radiant_fish_in_own_column(tmp_path):
    day = setup_book(tmp_path)[-1].fishing_day()
    groups = fishing_card._split_fish(day.fish)
    assert [groups[key][0][0] for key in ('radiant','gold','purple','')] == ['赤魟','月亮鱼','赤魟','沙丁鱼']
    assert sum(c for _,c,_ in groups['purple']) == 3
    assert day.fish['赤魟']['radiant'] == 1


def test_total_gold_uses_rarity_field(tmp_path):
    path, raw, _, index = setup_book(tmp_path)
    raw['totals'].update(total_gold_rarity_catches=4, total_gold_catches=2, total_purple_catches=5)
    raw['account_key'] = 'default'
    raw['updated_at'] = (util.now_local()+timedelta(days=1)).isoformat()
    save(path.parent.parent/'default.json',raw)
    stats = StatsSource(index.hub).load()
    assert stats.account == 'default'
    assert stats.gold == stats.gold_rarity == 4 and stats.gold_border == 2 and stats.purple == 5


def test_stats_source_reads_region_subdir(tmp_path):
    path, raw, _, index = setup_book(tmp_path)
    for i in range(8):
        save(path.with_name(f'1.new-catches-backup-{i}.json'), dict(raw, updated_at='2030-01-01T00:00:00Z'))
    save(path.parent.parent/'default.migrated-foo.json', dict(raw, account_key='default', updated_at='2030-01-01T00:00:00Z'))
    stats = StatsSource(index.hub, index.ledger).load()
    assert stats.account == 'CN:1' and stats.catches == 10 and index.ledger._selected == path


def test_account_label_is_readable():
    assert FishingStats(account='CN:100247541').account_label == '国服 100247541'
    assert FishingStats(account='JP:9988').account_label == '日服 9988'
    assert FishingStats(account='').account_label == ''


def test_round_never_uses_totals_or_last(tmp_path, monkeypatch):
    path, raw, bucket, index = setup_book(tmp_path, True)
    hub = index.hub
    events = EventStream(hub)
    state = LiveState(hub, events, index.perf, StatsSource(hub,index.ledger), HostConfigSource(hub), index)
    monkeypatch.setattr(state_mod.processes, 'host_processes', lambda: [state_mod.processes.HostProcess(1,'MaaPetit.exe')])
    now = util.now_local()
    monkeypatch.setattr(state_mod, 'read_runtime', lambda *_: state_mod.Runtime('running', now.timestamp()))
    events.current = SessionState(action='MaaPetit_CoastalFishing',started_at=now,last_event_at=now)
    session = bucket['sessions'][0]
    session['started_at'] = now.isoformat()
    save(path,raw)
    assert state.round_stats(0).catches == 10
    events.current.action = 'MaaPetit_Assist_Fishing'
    assert task_category(events.current.action) == 'assist'
    assert not state.round_stats(0).active and state.snapshot(0).progress_catches is None
    assert state.snapshot(0).current is None
    events.current.action = 'MaaPetit_CoastalFishing'
    session['status'] = 'completed'
    raw['totals']['total_catches'] += 30
    save(path,raw)
    assert state.round_stats(0).issue and state.snapshot(0).progress_catches is None
    events.current = None
    assert not state.round_stats(0).finished and index.ledger.last_session().catches == 10


def test_stat_day_cutoff_at_six():
    now = datetime(2026,12,12,6).astimezone()
    assert util.stat_day(now-timedelta(seconds=1)).isoformat() == '2026-12-11'
    assert util.stat_day(now).isoformat() == '2026-12-12'


def test_fishing_day_splits_at_six_am(tmp_path):
    path,raw,bucket,index = setup_book(tmp_path)
    boundary = util.stat_day_start(util.stat_day())
    prev = boundary.date()-timedelta(days=1)
    older = deepcopy(bucket)
    older['sessions'][0].update(started_at=(boundary-timedelta(hours=5)).isoformat(), ended_at=(boundary+timedelta(hours=1)).isoformat())
    raw['days'] = {prev.isoformat():older}
    save(path,raw)
    assert index.fishing_day(prev).catches == 10 and not index.fishing_day().sessions
    assert index.fishing_series() == [dict(day=prev.isoformat(),catches=10)]


def test_daily_radiant_not_backfilled_from_totals(tmp_path):
    path,raw,bucket,index = setup_book(tmp_path)
    bucket['summary']['radiant_catches'] = 0
    bucket['sessions'][0].update(radiant_catches=0,radiant_fish={})
    save(path,raw)
    assert index.ledger.stats().radiant == 1
    assert index.fishing_day().fish['赤魟'] == dict(count=3,rarity='purple',radiant=0)


def test_missing_ledger_ignores_logs(tmp_path):
    folder = tmp_path/'debug/messages'
    folder.mkdir(parents=True)
    now = util.now_local()
    with (folder/f'{now:%Y%m%d}-1.log').open('w',encoding='utf8') as stream:
        for msg in ['开始海岸巡逻自动钓鱼','第 1 竿触发新图鉴/渔获气泡「赤魟」【焕彩】。','海岸巡逻自动钓鱼已停止：共抛竿 3 次，完成收竿 3 次；渔获统计：赤魟[紫] ×3。']:
            stream.write(json.dumps(dict(timestamp=now.isoformat(),pid=1,action='MaaPetit_CoastalFishing',message=msg),ensure_ascii=False)+'\n')
    hub=SourceHub(str(tmp_path))
    index=HistoryIndex(hub,PerfSource(hub))
    assert not index.fishing_day().fish and index.fishing_day().issue
    assert index.last_fishing_session() is None and not index.days()


def test_account_switch_corruption_and_recovery(tmp_path):
    path,raw,_,index = setup_book(tmp_path)
    other = path.with_name('2.json')
    save(other,dict(raw,account_key='CN:2',updated_at='2020-01-01T00:00:00Z'))
    assert index.ledger.stats().account == 'CN:1'
    path.write_text('{',encoding='utf8')
    assert index.fishing_day().issue and not index.days()
    save(path,raw)
    assert index.fishing_day().catches == 10
    save(other,dict(raw,account_key='CN:2',updated_at='2030-01-01T00:00:00Z',days={}))
    assert index.ledger.stats().account == 'CN:2' and not index.days()
    assert not index.fishing_day().issue


def test_invalid_book_and_missing_fields(tmp_path):
    path,raw,bucket,index = setup_book(tmp_path)
    for change in (dict(scope='harvest_stats'),dict(schema_version=9),dict(account_key='CN:9')):
        save(path,dict(raw,**change))
        assert index.ledger.doc() is None
    del bucket['summary']['purple_catches']
    save(path,raw)
    assert '未记录' in cards.daily_fishing_text(index.fishing_day())
    assert not index.days()


def test_harvest_is_independent(tmp_path):
    _,_,_,index = setup_book(tmp_path)
    path = tmp_path/'config/harvest_stats/CN/1.json'
    path.parent.mkdir(parents=True)
    save(path,dict(schema_version=1,scope='harvest_stats',account_key='CN:1',updated_at=util.now_local().isoformat(),
                   kinds={'shore':dict(totals=dict(total_catches=31)), 'insect':dict(totals=dict(total_catches=17))}))
    assert index.ledger.harvest_status() == '赶海 31 · 捕虫 17'
    assert index.ledger.stats().catches == 10


def test_task_modes():
    assert task_category('MaaPetit_Assist_Fishing') == 'assist'
    assert task_category('MaaPetit_InlandLakeFishing') == task_category('MaaPetit_BazaarBridgeFishing') == 'fishing'
    assert task_category('MaaPetit_UnknownFishing') == 'other'
