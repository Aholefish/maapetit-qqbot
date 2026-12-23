"""指令引擎端到端（本地 mock，不发 QQ）。"""

import asyncio

from maapetit_bot import settings
from maapetit_bot.core.service import ConfigStoreSingleton, Kernel


def _make_kernel(temp_home, host_path):
    store = settings.ConfigStore()
    cfg = store.load()
    cfg.host_path = str(host_path)
    cfg.setup_done = True
    store.save(cfg)
    ConfigStoreSingleton._instance = store
    kernel = Kernel(force_mock=True)
    kernel.events.seed()
    return kernel


def test_status_stats_logs(temp_home, host_path):
    kernel = _make_kernel(temp_home, host_path)

    async def run():
        status = await kernel.handle_text("在干啥")
        assert "运行中" in status.text or "MaaPetit" in status.text
        stats = await kernel.handle_text("钓了多少")
        assert "钓鱼总账" in stats.text
        logs = await kernel.handle_text("日志 3")
        assert logs.text.count("\n") >= 3
        tasks = await kernel.handle_text("挂了哪些")
        assert "任务列表" in tasks.text
        unknown = await kernel.handle_text("今天天气怎么样")
        assert "没听懂" in unknown.text
        stop = await kernel.handle_text("停止")
        assert 'QQ 停止未启用' in stop.text and 'MXU' not in stop.text
        return status

    asyncio.run(run())


def test_report_returns_png(temp_home, host_path):
    kernel = _make_kernel(temp_home, host_path)

    async def run():
        reply = await kernel.handle_text("周报")
        assert "周报" in reply.text
        if kernel.history.report(7)["current"]:
            assert reply.images and reply.images[0].startswith(b"\x89PNG"), "移除控制台趋势图不应影响 QQ 周报"
        else:
            assert not reply.images
        detail = await kernel.handle_text("详情")
        assert "周报" in detail.text
        return reply

    asyncio.run(run())


def test_fishing_daily_and_round(temp_home, host_path):
    from maapetit_bot import util
    from test_ledger import _write_ledger

    _write_ledger(host_path, util.stat_day())
    kernel = _make_kernel(temp_home, host_path)

    async def run():
        daily = await kernel.handle_text("今日统计")
        assert "今日 ·" in daily.text
        # 账本今天没有桶时只回文字；有场次才发图
        if "没有钓鱼记录" not in daily.text:
            assert daily.images and daily.images[0][:4] == b"\x89PNG"
        round_reply = await kernel.handle_text("本轮")
        assert "本轮" in round_reply.text
        return daily

    asyncio.run(run())


def test_testbench_preview(temp_home, host_path):
    kernel = _make_kernel(temp_home, host_path)
    result = kernel.engine.preview("现在到底在干啥呀")
    assert result["route"]["intent"] == "status"
    assert result["hit"] is True
    missed = kernel.engine.preview("随便说点啥")
    assert missed["hit"] is False


def test_console_and_engine_share_render(temp_home, host_path):
    from datetime import timedelta
    from test_ledger import _write_ledger
    from maapetit_bot import util
    kernel = _make_kernel(temp_home, host_path)
    kernel.cfg.host_path = str(temp_home)
    kernel.hub.host_path = str(temp_home)
    from datetime import datetime
    kernel.events.current = None
    kernel.hub.set_health('events', '事件流', True)
    kernel.hub.set_health('hostcfg', 'MXU 配置', True)
    kernel.hub.set_health('perf', '性能记录', True)
    kernel.alerts.enabled = False
    kernel.alerts._host_alive_prev = True
    now = util.now_local()
    _write_ledger(temp_home, util.stat_day(), running=True)
    p = temp_home/'config/fishing_stats/CN/1.json'
    import json
    book = json.loads(p.read_text('utf8'))
    book['days'][util.stat_day().isoformat()]['sessions'][0]['started_at'] = (now-timedelta(minutes=2)).isoformat()
    old = now - timedelta(days=1)
    yesterday = (util.stat_day() - timedelta(days=1)).isoformat()
    book['days'][yesterday] = json.loads(json.dumps(book['days'][util.stat_day().isoformat()]))
    previous = book['days'][yesterday]['sessions'][0]
    previous['started_at'] = (old-timedelta(minutes=2)).isoformat()
    previous['ended_at'] = old.isoformat()
    previous['status'] = 'completed'
    p.write_text(json.dumps(book), encoding='utf8')
    from maapetit_bot.web import templates
    routes = {route.path: route.endpoint for route in kernel.web.app.routes}
    assert '/api/fishing.png' in routes and not any('trend' in p for p in routes)
    render = routes['/api/fishing.png']
    from types import SimpleNamespace
    kernel.events.current = SimpleNamespace(action='MaaPetit_CoastalFishing', started_at=now-timedelta(minutes=2),
                                            last_event_at=now,last_message='',pid=1,cooking_rounds=0)
    from maapetit_bot.sources.runtime import Runtime
    from unittest.mock import patch
    @patch('maapetit_bot.core.state.read_runtime', return_value=Runtime('running', (now-timedelta(minutes=2)).timestamp()))
    async def requests(_runtime):
        for mode in ('total','daily','yesterday','round','last','bad'):
            with __import__('unittest.mock',fromlist=['patch']).patch('maapetit_bot.core.state.processes.host_processes',return_value=[SimpleNamespace(pid=1)]):
                res = await render(mode)
            assert (res.status_code == 400 and mode == 'bad') or (res.status_code == 200 and res.body[:4] == b'\x89PNG'), (mode,res.status_code)
    asyncio.run(requests())
    html = templates.CONSOLE_HTML
    assert 's-streak' not in html and 'failure_streak' not in html
    assert 'id="s-status-shot"' in html and 'id="s-report-time"' in html and 'trend' not in html
    diag = asyncio.run(routes['/api/diag']())
    assert diag['harvest'] and any(s['key'] == 'ledger' and s['ok'] for s in diag['sources'])
    reply = kernel.engine._fishing_last()
    assert reply.images[0].startswith(b'\x89PNG') and '10' in reply.text
