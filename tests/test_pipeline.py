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
    now = datetime.now().astimezone()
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
        await alerts.handle_new_events(new_events)
        outbox = temp_home / "data" / "logs" / "mock-outbox.log"
        assert outbox.exists()
        content = outbox.read_text(encoding="utf-8")
        assert "已停止" in content
        assert "失败现场" in content

    asyncio.run(run())
