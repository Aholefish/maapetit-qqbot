"""管道冒烟：D1 增量 → 告警 → mock QQ 出站。"""

import asyncio
import json
from datetime import datetime, timedelta

from maapetit_bot import settings
from maapetit_bot.core.alerts import AlertEngine
from maapetit_bot.core.state import LiveState
from maapetit_bot.platform.qq import QQService
from maapetit_bot.sources import (
    EventStream,
    HistoryIndex,
    HostConfigSource,
    PerfSource,
    SourceHub,
    StatsSource,
)


def test_event_to_alert_to_outbox(tmp_path, temp_home):
    host = tmp_path / "host"
    messages = host / "debug" / "messages"
    messages.mkdir(parents=True)
    log = messages / "20261210-111.log"
    # client-main.log records local wall time; runs.json uses the same instant as epoch ms.
    now = datetime.fromisoformat("2026-12-20T09:30:00+08:00").astimezone()
    start = now - timedelta(minutes=20)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "timestamp": start.isoformat(timespec="milliseconds"),
                    "pid": 1,
                    "action": "MaaPetit_AutoCook",
                    "message": "自动做菜已启动（目标品质 金）……",
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    hub = SourceHub(str(host))
    events = EventStream(hub)
    events.seed()
    perf = PerfSource(hub)
    stats = StatsSource(hub)
    hostcfg = HostConfigSource(hub)
    history = HistoryIndex(hub, perf)
    state = LiveState(hub, events, perf, stats, hostcfg, history)
    cfg = settings.Config()
    cfg.whitelist = ["openid:self"]
    qq = QQService(lambda: cfg, lambda text, conv: None, __import__("logging").getLogger("test"), mock=True)
    alerts = AlertEngine(state, events, perf, history, lambda: cfg, send=qq.broadcast)

    async def run():
        await qq.start()
        with log.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "timestamp": now.isoformat(timespec="milliseconds"),
                        "pid": 1,
                        "action": "MaaPetit_CoastalFishing",
                        "message": "失败现场：{\"stage\": \"coastal_hidden_hud_stuck\", \"reason\": \"主界面工具栏持续被未知界面遮挡\"}",
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        new_events = events.poll()
        assert new_events, "应读到新增失败事件"
        assert new_events[0].severity == "critical"
        from unittest.mock import patch, AsyncMock
        from maapetit_bot.win32.processes import HostProcess
        (host / 'config').mkdir(exist_ok=True)
        (host / 'config/runs.json').write_text(json.dumps([dict(startedAt=int(start.timestamp()*1000),
            finishedAt=int(now.timestamp()*1000), outcome='failed', tasks=[[7, 'Failed']])]))
        (host / 'debug/client-main.log').write_text(
            f'{start:%Y-%m-%d %H:%M:%S} INFO [MAA] 任务已提交, taskIds: [7]\n'
            f'{now:%Y-%m-%d %H:%M:%S} DEBUG [App] 收到 state-changed, kind: run-finished\n', encoding='utf8')
        with patch('maapetit_bot.core.state.processes.host_processes', return_value=[HostProcess(42, 'MaaPetit.exe', start.timestamp()-30)]), patch('asyncio.sleep', new_callable=AsyncMock):
            await alerts.handle_new_events(new_events)
            await asyncio.gather(*alerts._stop_checks.values())
        outbox = temp_home / "data" / "logs" / "mock-outbox.log"
        assert outbox.exists()
        content = outbox.read_text(encoding="utf-8")
        assert "已停止" in content
        assert "主界面工具栏持续被未知界面遮挡" in content

    asyncio.run(run())
