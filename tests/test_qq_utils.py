"""QQ 文本分片与告警去重逻辑。"""

from datetime import datetime, timedelta, timezone


FIXED_NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone(timedelta(hours=8)))

from maapetit_bot.platform.qq import MAX_CHUNK, chunk_text
from maapetit_bot import util


def test_short_text_single_chunk():
    parts, truncated = chunk_text("状态正常")
    assert parts == ["状态正常"]
    assert not truncated


def test_long_text_splits_and_flags():
    text = "\n".join(f"第 {i} 行事件内容" for i in range(1200))
    parts, truncated = chunk_text(text)
    assert len(parts) <= 4
    assert all(len(p) <= MAX_CHUNK + 40 for p in parts)
    assert truncated


def test_chunking_prefers_newline():
    text = "A" * 800 + "\n" + "B" * 800
    parts, _ = chunk_text(text)
    assert parts[0].startswith("A")
    assert len(parts) == 2


def test_empty_text():
    assert chunk_text("   ") == ([], False)


def test_quiet_hours_cross_midnight():
    start = util.parse_hhmm("23:00", FIXED_NOW.time())
    end = util.parse_hhmm("07:00", FIXED_NOW.time())
    assert util.in_range(FIXED_NOW.replace(hour=23), start, end)
    assert util.in_range(FIXED_NOW.replace(hour=3), start, end)
    assert not util.in_range(FIXED_NOW.replace(hour=9), start, end)
    plain_start = util.parse_hhmm("01:00", FIXED_NOW.time())
    plain_end = util.parse_hhmm("07:00", FIXED_NOW.time())
    assert util.in_range(FIXED_NOW.replace(hour=3), plain_start, plain_end)


def test_fmt_duration():
    assert util.fmt_duration(timedelta(hours=3, minutes=12)) == "3 小时 12 分"
    assert util.fmt_duration(timedelta(minutes=52)) == "52 分钟"
    assert util.fmt_duration(45) == "45 秒"
