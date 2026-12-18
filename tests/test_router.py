"""指令路由回归：别名、模糊句、繁体、参数、兜底。"""

from maapetit_bot.core.router import normalize, route


def test_normalize_strips_and_folds():
    assert normalize("  /状态 ") == "状态"
    assert normalize("@Bot  在干啥？") == "在干啥"
    assert normalize("ＳＴＡＴＵＳ") == "status"
    assert normalize("狀態") == "状态"


def test_exact_aliases():
    cases = {
        "状态": ("status", ""),
        "/状态": ("status", ""),
        "在干啥": ("status", ""),
        "还在跑吗": ("status", ""),
        "钓了多少": ("stats", ""),
        "报错了吗": ("log", ""),
        "来张图": ("screenshot", ""),
        "挂了哪些": ("tasks", ""),
        "今日统计": ("fishing_daily", ""),
        "昨日统计": ("fishing_yesterday", ""),
        "昨天钓况": ("fishing_yesterday", ""),
        "上轮": ("fishing_last", ""),
        "上一轮": ("fishing_last", ""),
        "本轮": ("fishing_round", ""),
        "今天总结": ("report", "today"),
        "周报": ("report", "weekly"),
        "日报": ("report", "daily"),
        "你会什么": ("help", ""),
        "停止": ("stop", ""),
    }
    for text, (intent, arg) in cases.items():
        result = route(text)
        assert result.intent == intent, (text, result)
        assert result.arg == arg, (text, result)


def test_help_slash_aliases():
    assert route("状态/进度").intent == "status"
    assert route("截图/游戏画面").intent == "screenshot"
    assert route("游戏画面").intent == "screenshot"


def test_fishing_stats_intents():
    assert route("今日统计").intent == "fishing_daily"
    assert route("今日钓鱼统计").intent == "fishing_daily"
    assert route("钓鱼统计").intent == "fishing_daily"
    assert route("本轮").intent == "fishing_round"
    assert route("这轮钓了多少").intent == "fishing_round"
    # 旧指令不受影响
    assert route("统计").intent == "stats"


def test_profile_aliases_match_prd_section_9():
    assert route("在干啥").intent == "status"
    assert route("现在在跑什么").intent == "status"
    assert route("战果").intent == "stats"
    assert route("看看屏幕").intent == "screenshot"
    assert route("出个报告").intent == "report"
    assert route("详情").intent == "detail"


def test_fuzzy_long_sentence():
    result = route("现在到底在干啥呀")
    assert result.intent == "status"
    assert 0.35 <= result.confidence < 1.0
    assert route("咋停了").intent == "log"
    assert route("是不是卡了").intent == "log"
    assert route("今天一共钓了几条鱼").intent == "stats"


def test_traditional_and_slash():
    assert route("狀態").intent == "status"
    assert route("統計").intent == "stats"
    assert route("報表").intent == "report"


def test_log_count_argument():
    assert route("日志 20").arg == "20"
    assert route("日志20").arg == "20"
    assert route("/日志 5").arg == "5"


def test_unknown_falls_back_to_help():
    result = route("今天天气怎么样")
    assert result.intent == "help"
    assert result.confidence == 0.0


def test_mention_prefix_ignored():
    assert route("@MaaPetitBot 状态").intent == "status"
