"""模糊指令路由：规则 + 关键词打分，不接大模型（PRD FR-3）。

匹配顺序：精确指令 → 别名表 → 正则/关键词打分 → 兜底帮助。
归一化包含：NFKC（全角→半角）、去空白与标点、繁→简、小写、去 @ 提及。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

INTENTS = (
    "status",
    "log",
    "screenshot",
    "stats",
    "fishing_daily",
    "fishing_yesterday",
    "fishing_round",
    "fishing_last",
    "tasks",
    "report",
    "help",
    "harvest_shore", "harvest_insect",
    "remote_start",
    "detail",
    "stop",
    "pause",
    "resume",
)

# 常见繁体 → 简体（覆盖指令高频字，完整 OpenCC 不在本期依赖内）
_TRAD = str.maketrans(
    {
        "狀": "状",
        "態": "态",
        "報": "报",
        "統": "统",
        "計": "计",
        "務": "务",
        "記": "记",
        "錄": "录",
        "暫": "暂",
        "繼": "继",
        "續": "续",
        "詳": "详",
        "幫": "帮",
        "協": "协",
        "圖": "图",
        "誌": "志",
        "掛": "挂",
        "嗎": "么",
        "麼": "么",
        "這": "这",
        "週": "周",
        "個": "个",
        "現": "现",
        "開": "开",
        "關": "关",
        "給": "给",
        "賺": "赚",
        "魚": "鱼",
        "獲": "获",
        "動": "动",
        "畫": "画",
        "面": "面",
        "錯": "错",
        "誤": "误",
        "異": "异",
        "當": "当",
        "機": "机",
        "電": "电",
        "腦": "脑",
        "檢": "检",
        "視": "视",
        "覺": "觉",
        "運": "运",
        "轉": "转",
        "進": "进",
        "行": "行",
        "還": "还",
        "在": "在",
        "啥": "啥",
        "沒": "没",
        "無": "无",
        "樣": "样",
        "總": "总",
        "結": "结",
        "數": "数",
        "據": "据",
        "戰": "战",
        "果": "果",
        "點": "点",
        "鐘": "钟",
        "時": "时",
        "間": "间",
        "長": "长",
        "幾": "几",
        "條": "条",
        "隻": "只",
        "張": "张",
        "請": "请",
        "問": "问",
        "謝": "谢",
        "對": "对",
        "說": "说",
        "會": "会",
        "能": "能",
        "麼": "么",
        "裏": "里",
        "裡": "里",
        "臺": "台",
        "灣": "湾",
        "鍋": "锅",
        "準": "准",
        "備": "备",
        "嗎": "么",
    }
)

_PUNCT_CATEGORIES = {"P", "S", "Z", "C"}
_MENTION_RE = re.compile(r"^(?:@\S+\s*)+")

# 精确别名：归一化后整句相等即 1.0 置信
ALIASES: dict[str, tuple[str, ...]] = {
    "status": (
        "状态",
        "在干啥",
        "在干嘛",
        "在干什么",
        "现在在跑什么",
        "跑什么",
        "进度",
        "进度如何",
        "怎么样",
        "还在跑吗",
        "还在吗",
        "情况",
        "汇报",
        "现在怎么样",
        "状态进度",
        "咋样了",
        "看一眼",
    ),
    "log": (
        "日志",
        "最近发生了什么",
        "最近发生什么",
        "报错了没",
        "报错了吗",
        "有啥消息",
        "消息",
        "记录",
        "最近日志",
        "出错了吗",
        "卡了吗",
        "咋停了",
        "怎么停了",
        "为什么停了",
        "看日志",
    ),
    "screenshot": (
        "截图",
        "画面",
        "看看屏幕",
        "看看画面",
        "现在什么画面",
        "来张图",
        "游戏画面",
        "拍张照",
        "图",
        "截个图",
        "看一眼画面",
    ),
    "stats": (
        "统计",
        "钓了多少",
        "数据",
        "战果",
        "战绩",
        "收获",
        "钓了几条",
        "鱼获",
        "多少条",
        "成果",
    ),
    "fishing_daily": (
        "今日统计",
        "今日钓鱼统计",
        "钓鱼统计",
        "今天钓况",
        "今日战果",
        "今天战绩",
        "今日钓鱼",
        "今天钓鱼",
        "当天统计",
    ),
    "fishing_yesterday": (
        "昨日统计",
        "昨天统计",
        "昨日",
        "昨天",
        "昨日钓况",
        "昨天钓况",
        "昨日钓鱼",
        "昨天钓鱼",
        "昨天钓了多少",
        "昨日战果",
        "昨天战果",
    ),
    "fishing_last": (
        "上轮",
        "上一轮",
        "上轮统计",
        "上一场",
        "上把",
        "最近一轮",
        "最近一场",
        "上轮钓了多少",
    ),
    "fishing_round": (
        "本轮",
        "本轮统计",
        "本轮钓鱼",
        "这轮",
        "这一轮",
        "当前轮",
        "这轮钓了多少",
        "本轮战果",
    ),
    "tasks": (
        "任务",
        "任务列表",
        "配置",
        "挂了哪些",
        "挂了什么",
        "挂了哪些任务",
        "任务状态",
        "在挂什么",
    ),
    "report": (
        "报表",
        "日报",
        "周报",
        "总结",
        "生成报告",
        "报告",
        "今天总结",
        "出个报告",
        "今日总结",
        "本周总结",
        "数据报表",
        "趋势",
    ),
    "help": (
        "帮助",
        "help",
        "能用啥",
        "指令",
        "你会什么",
        "菜单",
        "怎么用",
        "使用说明",
        "说明",
        "命令",
    ),
    "detail": (
        "详情",
        "展开",
        "更多",
        "全文",
        "看全文",
        "展开看看",
        "然后呢",
    ),
    "stop": (
        "停止",
        "停",
        "停一下",
        "别跑了",
        "取消任务",
        "结束任务",
        "收工",
        "停下",
        "中止",
    ),
    "remote_start": ("启动", "启动任务", "开始任务"),
    "pause": ("暂停", "先停一下", "挂起"),
    "resume": ("继续", "继续跑", "恢复", "接着跑", "恢复任务"),
}

# 关键词打分：(关键词, 权重)。与 ALIASES 互补，处理"现在到底在干啥呀"这类长句。
KEYWORDS: dict[str, tuple[tuple[str, float], ...]] = {
    "log": (
        ("咋停", 6.0),
        ("怎么停", 6.0),
        ("为什么停", 6.0),
        ("报错", 4.0),
        ("卡住", 4.0),
        ("卡了", 4.0),
        ("卡死", 4.0),
        ("异常", 3.0),
        ("错误", 3.0),
        ("失败", 3.0),
        ("最近发生", 4.0),
        ("日志", 3.0),
        ("记录", 2.0),
        ("消息", 1.5),
        ("出了什么事", 4.0),
        ("咋回事", 4.0),
    ),
    "stats": (
        ("钓", 3.5),
        ("鱼", 2.0),
        ("战果", 4.0),
        ("数据", 3.0),
        ("统计", 4.0),
        ("收获", 3.0),
        ("多少条", 4.0),
        ("赚了", 2.5),
    ),
    "status": (
        ("状态", 4.0),
        ("在干啥", 5.0),
        ("在干嘛", 5.0),
        ("进度", 3.5),
        ("还在跑", 5.0),
        ("在跑", 3.0),
        ("运行", 2.5),
        ("怎么样", 2.0),
        ("情况", 2.5),
        ("活着", 3.0),
        ("挂机", 2.0),
    ),
    "screenshot": (
        ("截图", 5.0),
        ("画面", 4.0),
        ("屏幕", 4.0),
        ("看图", 4.0),
        ("来张图", 5.0),
        ("拍张", 3.0),
    ),
    "fishing_daily": (
        "今日统计",
        "今日钓鱼统计",
        "钓鱼统计",
        "今天钓况",
        "今日战果",
        "今天战绩",
        "今日钓鱼",
        "今天钓鱼",
        "当天统计",
    ),
    "fishing_round": (
        "本轮",
        "本轮统计",
        "本轮钓鱼",
        "这轮",
        "这一轮",
        "当前轮",
        "这轮钓了多少",
        "本轮战果",
    ),
    "fishing_yesterday": (
        ("昨日统计", 6.0),
        ("昨天统计", 6.0),
        ("昨天钓况", 5.5),
        ("昨日战果", 5.0),
        ("昨天钓了", 5.0),
    ),
    "fishing_last": (
        ("上一轮", 5.5),
        ("上轮", 5.0),
        ("上一场", 5.0),
        ("最近一轮", 5.0),
        ("上把", 4.5),
    ),
    "fishing_round": (
        ("本轮", 5.0),
        ("这轮", 4.5),
        ("这一轮", 5.0),
        ("当前轮", 4.5),
    ),
    "fishing_daily": (
        ("今日统计", 6.0),
        ("今日钓鱼", 6.0),
        ("今天钓况", 6.0),
        ("钓鱼统计", 5.0),
        ("今日战果", 5.5),
    ),
    "tasks": (
        ("任务", 3.5),
        ("配置", 3.0),
        ("挂了哪些", 5.0),
        ("挂了什么", 5.0),
    ),
    "report": (
        ("报表", 5.0),
        ("日报", 5.0),
        ("周报", 5.0),
        ("总结", 4.0),
        ("报告", 4.0),
        ("趋势", 3.0),
        ("效率", 2.0),
    ),
    "help": (
        ("帮助", 5.0),
        ("能用啥", 5.0),
        ("指令", 4.0),
        ("你会什么", 5.0),
        ("怎么用", 4.0),
        ("菜单", 4.0),
    ),
    "detail": (("详情", 5.0), ("展开", 4.0), ("全文", 5.0), ("更多", 3.0)),
    "stop": (("停止", 5.0), ("别跑了", 5.0), ("收工", 4.0), ("结束任务", 5.0)),
}

# 同分时按此顺序取（越靠前越具体）
_PRIORITY = [
    "stop",
    "screenshot",
    "fishing_last",
    "fishing_round",
    "fishing_yesterday",
    "fishing_daily",
    "log",
    "stats",
    "tasks",
    "report",
    "status",
    "detail",
    "help",
]

# 控制台「指令说明」用：指令 → (作用, 主说法)
COMMAND_DOCS: list[tuple[str, str, str]] = [
    ('harvest_shore', '消息中包含“赶海”即可查询赶海总账长图', '赶海'),
    ('harvest_insect', '消息中包含“捕虫”即可查询捕虫总账长图', '捕虫'),
    ("status", "查当前任务、已跑时长、本轮渔获与累计概况", "状态"),
    ("stats", "全部钓鱼数据：累计上鱼、品质分布、渔获统计（带图）", "统计"),
    ("fishing_daily", "今日钓鱼数据：场次、分模式、渔获统计（带图）", "今日统计"),
    ("fishing_yesterday", "昨日（06:00 起）钓鱼数据与长图，早报同源", "昨日统计"),
    ("fishing_round", "本轮任务数据：与开始时的差值、本轮渔获（带图）", "本轮"),
    ("fishing_last", "最近一场已结束的钓鱼数据与长图", "上轮"),
    ("screenshot", "截一张当前全屏画面发回来", "截图"),
    ("log", "最近事件，可带条数，如「日志 20」", "日志"),
    ("tasks", "已启用任务列表与运行状态（只读）", "任务"),
    ("report", "日报 / 周报与趋势", "报表"),
    ("detail", "展开上一条被截断的长内容", "详情"),
    ("remote_start", "任务停止且宿主在线时，发送控制台设定的开始任务快捷键", "启动"),
    ("stop", "启用停止快捷键和 QQ 停止后，仅白名单私聊且确认任务运行时发送一次配置的停止快捷键。预约：/停止 5小时 或 /停止 01:00；查询 /定时，取消 /取消定时", "停止"),
    ("help", "返回指令速查", "帮助"),
]


def command_docs() -> list[dict[str, object]]:
    """给控制台用的指令清单：主说法 + 全部别名。"""
    rows: list[dict[str, object]] = []
    for intent, desc, primary in COMMAND_DOCS:
        aliases = [a for a in dict.fromkeys(ALIASES.get(intent, ())) if a != primary][:8]
        rows.append({"intent": intent, "cmd": primary, "desc": desc, "aliases": aliases})
    return rows


_PREFIX_RE = re.compile(r"^/?([a-z\u4e00-\u9fff]{1,8})\s*(\d{1,3})?$")
_REPORT_WEEK = ("周报", "本周", "这周", "一周", "近7天", "近七天")
_REPORT_DAY = ("日报", "今天", "今日", "昨天", "昨日", "当天")

MIN_CONFIDENCE = 0.35


@dataclass
class Route:
    intent: str
    confidence: float = 0.0
    arg: str = ""
    matched: str = ""
    raw: str = ""

    @property
    def ok(self) -> bool:
        return self.intent in INTENTS and self.confidence >= MIN_CONFIDENCE

    def as_dict(self) -> dict[str, object]:
        return {
            "intent": self.intent,
            "confidence": round(self.confidence, 2),
            "arg": self.arg,
            "matched": self.matched,
            "raw": self.raw,
        }


def normalize(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = _MENTION_RE.sub("", text.strip())
    text = text.translate(_TRAD).lower()
    kept = []
    for ch in text:
        if ch.isspace():
            continue
        if unicodedata.category(ch)[0] in _PUNCT_CATEGORIES:
            continue
        kept.append(ch)
    return "".join(kept)


_ALIAS_INDEX: dict[str, str] = {}
for _intent, _phrases in ALIASES.items():
    for _phrase in _phrases:
        _ALIAS_INDEX.setdefault(normalize(_phrase), _intent)


def route(text: str) -> Route:
    raw = text or ""
    command = raw.strip().replace('／', '/')
    if command.removeprefix('/').startswith(('开始自动流', '停止自动流')):
        return Route('help', 0.0, matched='未命中', raw=raw)
    harvest = re.search(r'赶海|捕虫', raw)
    if harvest:
        keyword = harvest.group()
        intent = 'harvest_shore' if keyword == '赶海' else 'harvest_insect'
        return Route(intent, 1.0, matched=keyword, raw=raw)
    norm = normalize(raw)
    if any(word in norm for word in ('赶海', '捕虫', '抓虫')) or command in ('/收获', '/收获统计'):
        return Route('help', 0.0, matched='未命中', raw=raw)
    if not norm:
        return Route("help", 0.0, matched="空消息", raw=raw)

    # 1) 精确别名
    intent = _ALIAS_INDEX.get(norm)
    if intent:
        return _with_arg(Route(intent, 1.0, matched=norm, raw=raw), norm)

    # 2) 前缀 + 参数（日志20 / 报表周报 已在别名覆盖，这里处理数字参数）
    match = _PREFIX_RE.match(norm)
    if match and match.group(2):
        head = match.group(1)
        head_intent = _ALIAS_INDEX.get(head) or _ALIAS_INDEX.get(head.rstrip("/"))
        if head_intent:
            route_obj = Route(head_intent, 0.9, matched=head, raw=raw)
            return _with_arg(route_obj, norm)

    # 3) 关键词打分
    scores = _score(norm)
    if scores:
        best_intent, best_score, matched = max(
            scores, key=lambda item: (item[1], -_PRIORITY.index(item[0]) if item[0] in _PRIORITY else 0)
        )
        confidence = min(0.95, round(best_score / 7.0, 2))
        if confidence >= MIN_CONFIDENCE:
            return _with_arg(Route(best_intent, confidence, matched=matched, raw=raw), norm)

    # 4) 兜底
    return Route("help", 0.0, matched="未命中", raw=raw)


def _score(norm: str) -> list[tuple[str, float, str]]:
    result: list[tuple[str, float, str]] = []
    for intent, keywords in KEYWORDS.items():
        total = 0.0
        matched = ""
        for keyword, weight in keywords:
            if normalize(keyword) in norm:
                total += weight
                matched = matched or keyword
        if total:
            result.append((intent, total, matched))
    return result


def _with_arg(route_obj: Route, norm: str) -> Route:
    if route_obj.intent == "log":
        numbers = re.findall(r"\d{1,3}", norm)
        if numbers:
            count = max(1, min(50, int(numbers[-1])))
            route_obj.arg = str(count)
    elif route_obj.intent == "report":
        if any(word in norm for word in _REPORT_WEEK):
            route_obj.arg = "weekly"
        elif any(word in norm for word in ("今天", "今日", "当天")):
            route_obj.arg = "today"
        elif any(word in norm for word in ("昨天", "昨日", "上一天")):
            route_obj.arg = "yesterday"
        else:
            # 不带参数时默认昨日：与早上自动推送的日报口径一致
            route_obj.arg = "daily"
    return route_obj


def examples() -> str:
    return "在干啥 / 进度 / 还在跑吗 → 状态；钓了多少 / 战果 → 统计；报错了吗 / 咋停了 → 日志；看看画面 / 来张图 → 截图；今天总结 / 出个报告 → 报表"
