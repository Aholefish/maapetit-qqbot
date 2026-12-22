"""D1 解析回归：用宿主真实日志样本校验分类、渔获解析与会话重建。"""

from maapetit_bot.sources.events import (
    EventStream,
    SourceHub,
    classify,
    parse_fish,
    parse_session_summary,
    scan_history,
)

SUMMARY = (
    "海岸巡逻自动钓鱼已停止：共抛竿 540 次，完成收竿 523 次，折返 14 次，自动进食 29 次，"
    "顺手领足迹 17 项；渔获统计：月亮鱼[金] ×1、主刺盖鱼[紫] ×18、赤魟[紫] ×13、"
    "沙丁鱼 ×72（未识别名称 ×9）。"
)


def test_classify_heartbeat():
    assert classify("MaaPetit_Daily_Message", "MaaPetit ready") == ("info", "heartbeat")


def test_classify_stop_summary_is_session_end():
    severity, kind = classify("MaaPetit_CoastalFishing", SUMMARY)
    assert kind == "session_end"
    assert severity == "info"


def test_classify_safe_stop_with_summary_is_normal_end():
    """"材料耗尽…自动做菜安全停止" 是正常收尾，不再当成失败。"""
    message = "「开始烹饪」按钮变为不可用（已完成 49 轮），自动做菜安全停止。"
    severity, kind = classify("MaaPetit_AutoCook", message)
    assert (severity, kind) == ("info", "session_end")


def test_classify_bare_safe_stop_is_pending():
    """只有停止语义、没有统计的句子先挂起，等汇总句到达再关闭会话。"""
    message = "已偏离海岸较远且周围未重新发现海面，海岸巡逻安全停止，避免在障碍物处卡住。"
    severity, kind = classify("MaaPetit_CoastalFishing", message)
    assert (severity, kind) == ("info", "stopping")


def test_classify_new_style_summary_is_session_end():
    """MaaPetit 0.2.6 把收尾句改成「…自动钓鱼结束：共抛竿 492 次…」。"""
    message = (
        "海岸巡逻自动钓鱼结束：共抛竿 492 次，完成收竿 490 次（含金边 1 次），"
        "自动进食 12 次；渔获统计：沙丁鱼 ×490（未识别名称 ×4）。"
    )
    severity, kind = classify("MaaPetit_CoastalFishing", message)
    assert (severity, kind) == ("info", "session_end")


def test_task_category_splits_fishing_and_cooking():
    from maapetit_bot.sources.events import task_category

    assert task_category("MaaPetit_CoastalFishing") == "fishing"
    assert task_category("MaaPetit_FishingSpot") == "fishing"
    assert task_category("MaaPetit_AutoCook") == "cooking"
    assert task_category("MaaPetit_Exploration") == "assist"
    assert task_category("MaaPetit_CloseGame") == "system"


def test_classify_host_task_lifecycle_messages():
    assert classify('MaaPetit_CoastalFishing', '开始执行任务, 数量: 1') == ('info', 'session_start')
    assert classify('MaaPetit_CoastalFishing', '任务已提交, taskIds: [42]') == ('info', 'session_start')
    assert classify('MaaPetit_CoastalFishing', '自动流已暂停') == ('info', 'session_paused')
    assert classify('MaaPetit_CoastalFishing', '自动流已恢复') == ('info', 'session_resumed')


def test_classify_failure_scene_is_critical():
    severity, kind = classify("MaaPetit_CoastalFishing", '失败现场：{"stage": "action_failed"}')
    assert severity == "critical"
    assert kind == "failure"


def test_classify_waypoint_timeout_is_warn_only():
    severity, kind = classify("MaaPetit_CoastalFishing", "码头 3-DOF 绕行超时退出（耗时=11.23s）。")
    assert severity == "warn"
    assert kind == "progress"


def test_parse_fish_counts_and_rarity():
    fish, gold, purple = parse_fish(SUMMARY)
    names = {f.name: (f.count, f.rarity) for f in fish}
    assert names["月亮鱼"] == (1, "gold")
    assert names["主刺盖鱼"] == (18, "purple")
    assert names["沙丁鱼"] == (72, "")
    assert "未识别名称" not in names
    assert gold == 1 and purple == 31


def test_parse_session_summary_fields():
    from datetime import datetime

    ended = datetime.now().astimezone()
    record = parse_session_summary("MaaPetit_CoastalFishing", SUMMARY, ended, ended)
    assert record.casts == 540
    assert record.retracts == 523
    assert record.eats == 29
    assert record.footprints == 17
    assert record.catches == sum(f.count for f in record.fish) + record.unidentified
    assert record.abnormal is False


def test_tree_stopped_summary():
    from maapetit_bot.sources.events import classify
    assert classify('MaaPetit_TreeChopping', '自动砍树已停止（共完成 61 处砍树点）。') == ('info', 'session_end')
    assert classify('MaaPetit_TreeChopping', '自动砍树已停止。')[1] == 'stopping'


def test_seed_real_logs(host_path):
    import pytest

    hub = SourceHub(str(host_path))
    stream = EventStream(hub)
    seeded = stream.seed()
    # 宿主会清理 debug/messages（0.2.6 实测 17:57 只剩 1 个文件），
    # 日志量不足时只验证不崩溃，历史统计改由账本覆盖（PRD v2）
    if seeded < 20:
        pytest.skip("宿主已清理调试日志，跳过历史回归")
    assert len(stream.ring) <= 500
    # 心跳不进可见缓冲
    assert all(e.kind != "heartbeat" for e in stream.ring)
    # Real logs are ephemeral and may contain only an active session. Lifecycle
    # completion is covered by deterministic fixtures in this test module.
    assert hub.health()


def test_scan_history_real(host_path):
    from datetime import datetime, timedelta

    import pytest

    since = datetime.now().astimezone() - timedelta(days=5)
    records = scan_history(host_path / "debug" / "messages", since)
    if not records:
        pytest.skip("宿主已清理调试日志，历史会话改由账本提供")
    assert all(r.ended_at >= since for r in records)
    # 日志可能只保留砍树等非钓鱼会话，或整场空竿。固定样例另行验证正数渔获。
    assert all(r.catches >= 0 for r in records)
    if any(r.fish for r in records):
        assert any(r.catches > 0 for r in records)


def test_scan_history_pond_fixture(tmp_path):
    from datetime import datetime, timedelta
    import json
    now = datetime.now().astimezone()
    path = tmp_path / now.strftime('%Y%m%d-123.log')
    lines = [json.dumps(dict(timestamp=(now - timedelta(seconds=2-i)).isoformat(), pid=123,
                             action='MaaPetit_InlandLakeFishing', message=text), ensure_ascii=False)
             for i, text in enumerate(['开始鱼塘自动钓鱼……', '鱼塘巡逻预判：镜头位移无法确认，水域检查后提前量 (0.0,0.0)px。',
                                       '鱼塘自动钓鱼已停止：共抛竿 3 次；渔获统计：沙丁鱼 ×2。'])]
    path.write_text('\n'.join(lines) + '\n', encoding='utf8')
    records = scan_history(tmp_path, now - timedelta(minutes=1))
    assert len(records) == 1 and records[0].catches == 2 and not records[0].abnormal


def test_poll_is_incremental(tmp_path):
    hub = SourceHub(str(tmp_path))
    messages = tmp_path / "debug" / "messages"
    messages.mkdir(parents=True)
    log = messages / "20261210-1.log"
    log.write_text('{"timestamp":"2026-12-10T10:00:00.000+08:00","pid":1,"action":"MaaPetit_CoastalFishing","message":"开始海岸巡逻自动钓鱼……"}\n', encoding="utf-8")
    stream = EventStream(hub)
    stream.seed()
    with log.open("a", encoding="utf-8") as fh:
        fh.write('{"timestamp":"2026-12-10T10:01:00.000+08:00","pid":1,"action":"MaaPetit_CoastalFishing","message":"上钩一条沙丁鱼"}\n')
    new = stream.poll()
    assert len(new) == 1
    assert new[0].message == "上钩一条沙丁鱼"
    assert stream.poll() == []


def test_radiant_events_count_into_session(tmp_path):
    """焕彩必须按「真的钓到」逐条累计，而不是跟着鱼名走。"""
    import json
    from datetime import datetime, timedelta

    from maapetit_bot.sources import EventStream, SourceHub

    now = datetime.now().astimezone()
    folder = tmp_path / "debug" / "messages"
    folder.mkdir(parents=True)
    rows = [
        ("开始海岸巡逻自动钓鱼（无限巡逻）……", 5),
        ("第 12 竿触发新图鉴/渔获气泡「赤魟」【焕彩】（红线控线 4 次）。", 4),
        ("第 33 竿触发新图鉴/渔获气泡「赤魟」【焕彩】（红线控线 2 次）。", 3),
        ("第 40 竿成功收竿（沙丁鱼）（红线控线 0 次）。", 2),
    ]
    with (folder / "20261212-1000.log").open("w", encoding="utf-8") as fh:
        for message, minutes in rows:
            fh.write(
                json.dumps(
                    {
                        "timestamp": (now - timedelta(minutes=minutes)).isoformat(timespec="milliseconds"),
                        "pid": 1000,
                        "action": "MaaPetit_CoastalFishing",
                        "message": message,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    hub = SourceHub(str(tmp_path))
    stream = EventStream(hub)
    stream.seed()
    assert stream.current is not None
    assert stream.current.radiant == 2, "只有两条【焕彩】气泡才算焕彩"
    assert stream.current.radiant_fish == {"赤魟": 2}
