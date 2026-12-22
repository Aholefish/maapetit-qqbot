"""卡片文案：所有面向 QQ/网页的文本都集中在这里，方便统一口径与验收对照。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from .. import util
from ..core.state import Snapshot, TASK_STATE_LABELS
from ..sources.events import Event, SessionRecord, action_label, parse_session_summary, task_category
from ..sources.history import DayStats
from ..sources.stats import FishingStats, quality_counts

HELP_TEXT = """🤖 MaaPetit QQ 助手

状态：当前任务、已跑时长、本轮渔获
统计：全部钓鱼数据
今日统计：今天（06:00 起）的钓鱼数据（带图）
昨日统计：昨天（06:00 起）的钓鱼数据（带图）
本轮统计：当前这一轮的实时数据（带图）
上轮：最近一场已结束的钓鱼（带图）
截图：当前电脑画面
日志：最近事件，可加数字，如「日志 20」
任务：已启用任务与状态
报表：日报（默认昨天）/ 周报，可加「今天」
详情：展开上一条长内容
消息中包含“赶海”或“捕虫”即可查看对应总账长图
启动：任务停止时尝试发送控制台设置的开始快捷键
停止：默认提示到 MXU 停止，开启远程停止后可发送一次停止快捷键
帮助：本速查

直接说也行：在干啥 / 钓了多少 / 今日钓况 / 昨天钓况 / 这轮钓了多少 / 上一轮 / 报错了吗 / 来张图 / 今天总结"""

NOT_UNDERSTOOD = "没听懂 🤔 试试：状态 / 日志 / 截图 / 统计 / 任务 / 报表 / 帮助"


def status_card(snap: Snapshot) -> str:
    lines: list[str] = []
    if snap.health_warning:
        lines.append(snap.health_warning)
    if not snap.host_alive:
        lines.append("😴 MaaPetit 未运行")
        last = snap.session_events[0] if snap.session_events else None
        if last:
            lines.append("")
            lines.append(f"最后事件 {last.time_text} {last.short(60)}")
        lines.append("启动 MaaPetit 后会自动接上")
        if snap.today_sessions:
            lines.append(
                f"今天已跑 {snap.today_sessions} 个任务 · {util.fmt_duration(snap.today_minutes * 60)}"
            )
        return "\n".join(lines)

    if not snap.current:
        state = snap.runtime.phase
        if state == 'running':
            lines.append('宿主任务运行中，暂未取得任务明细')
        elif state == 'preparing':
            lines.append('宿主正在准备任务')
        elif state == 'idle':
            lines.append('当前没有任务在跑（宿主空闲）')
        else:
            lines.append('暂时无法确认任务状态，未判定为停止')
        last = snap.session_events[0] if snap.session_events else None
        if last:
            lines.append("")
            lines.append(f"最近 {last.time_text} {last.short(70)}")
        lines.append("宿主正常（MaaPetit 已启动）")
        return "\n".join(lines)

    current = snap.current
    icon = _task_icon(current.action)
    if getattr(getattr(snap, 'runtime', None), 'phase', '') == 'unknown':
        lines.append(f'{icon} {snap.current_label} · 近期有任务记录，当前状态待确认')
    else:
        lines.append(f"{icon} {snap.current_label} 运行中")
    lines.append("")
    elapsed = util.fmt_duration(snap.elapsed_seconds)
    if snap.limit_minutes:
        remain = max(0.0, snap.limit_minutes * 60 - snap.elapsed_seconds)
        lines.append(
            f"已跑 {elapsed} · 上限 {util.fmt_duration(snap.limit_minutes * 60)}"
            f"（剩 {util.fmt_duration(remain)}）"
        )
    else:
        lines.append(f"已跑 {elapsed}")

    rate = 0.0
    category = task_category(current.action)
    if snap.progress_catches is not None and snap.elapsed_seconds > 60:
        rate = snap.progress_catches / (snap.elapsed_seconds / 3600)
    if category == "fishing" and snap.progress_catches is not None and snap.progress_casts is not None:
        hit = snap.progress_catches / snap.progress_casts * 100 if snap.progress_casts else None
        parts = [f"本轮上鱼 {snap.progress_catches}", f"抛竿 {snap.progress_casts}"]
        if hit is not None:
            parts.append(f"命中 {hit:.1f}%")
        if rate >= 1:
            parts.append(f"时速 {rate:.1f} 条/时")
        lines.append(" · ".join(parts))
    elif category == "cooking":
        rounds = getattr(current, "cooking_rounds", 0)
        if rounds:
            lines.append(f"已完成 {rounds} 轮烹饪")

    last = snap.session_events[0] if snap.session_events else None
    if last:
        lines.append(f"最后动静 {last.time_text} {last.short(40)}")

    if snap.stats and not snap.stats.issue and category == "fishing":
        lines.append("")
        gold, purple, _, _ = quality_counts(snap.stats)
        lines.append(
            f"累计 {snap.stats.catches} 条 · 金 {gold} / 紫 {purple}"
            f" · 最佳 {snap.stats.best_per_hour:.1f} 条/时"
        )
    lines.append("宿主正常" + (" · QQ 已连接" if snap.qq_connected else ""))
    return "\n".join(lines)


def log_card(events: list[Event], requested: int, labels: dict[str, str] | None = None) -> str:
    if not events:
        return "🕐 还没有事件记录\n\n启动 MaaPetit 后会自动读取"
    lines = [f"🕐 最近 {len(events)} 条", ""]
    abnormal = 0
    for event in events:
        mark = "  "
        if event.severity == "critical":
            mark = "⚠️ "
            abnormal += 1
        elif event.severity == "warn":
            mark = "·  "
        label = action_label(event.action, labels)
        lines.append(f"{event.time_text} {mark}[{label}] {event.short(60)}")
    lines.append("")
    if abnormal:
        lines.append(f"共 {abnormal} 条异常 · 发「截图」看现场")
    else:
        lines.append("未发现异常")
    return "\n".join(lines)


def _quality_line(stats, *, show_radiant=False):
    gold, purple, _, unknown = quality_counts(stats)
    radiant = f' / 焕彩 {stats.radiant}' if show_radiant else ''
    return f'金 {gold} / 紫 {purple}{radiant} / 未识别 {unknown}'


def stats_card(stats: FishingStats | None, snap: Snapshot | None = None, profit=None) -> str:
    if stats and stats.issue:
        return f"累计统计 · {stats.issue}"
    if stats is None:
        return "📊 钓鱼总账\n\n账本暂不可用，请稍后重试或检查数据源"
    hours = stats.hours
    hit = stats.catches / stats.casts * 100 if stats.casts else None
    lines = ["📊 钓鱼总账", ""]
    if stats.account_label:
        lines.append(f"账号 {stats.account_label}")
    lines += [
        f"上鱼 {stats.catches} · 抛竿 {stats.casts} · 命中 {_pct(hit)}",
        _quality_line(stats, show_radiant=True),
        f"活跃 {stats.active_days} 天 · 累计 {hours:.1f} 小时 · 完成 {stats.completed_sessions}/{stats.sessions} 轮",
        f"最佳 {stats.best_per_hour:.1f} 条/时 · 平均 {stats.avg_per_hour:.1f} 条/时",
    ]
    profit_line = _profit_line(profit)
    if profit_line:
        lines.append(profit_line)
    top = sorted(stats.fish, key=lambda f: -f.count)[:5]
    if top:
        lines.append("🐟 收获前五：" + "、".join(f"{f.name} {f.count}" for f in top))
    gold = sorted([f for f in stats.fish if f.rarity == "gold"], key=lambda f: -f.count)[:3]
    if gold:
        lines.append("💎 金品质：" + "、".join(f"{f.name} {f.count}" for f in gold))
    radiant = [f for f in stats.fish if f.radiant > 0]
    if radiant:
        lines.append("✦ 焕彩：" + "、".join(f"{f.name} {f.radiant}" for f in radiant))
    if snap and snap.current:
        lines.append("")
        lines.append(f"当前 {snap.current_label} · 已跑 {util.fmt_duration(snap.elapsed_seconds)}")
    return "\n".join(lines)


def tasks_card(snap: Snapshot, labels: dict[str, str] | None = None) -> str:
    if not snap.tasks:
        return "📋 任务列表\n\n读不到任务配置\n请在控制台初始化里确认 MaaPetit 路径"
    groups: dict[str, list] = {}
    for task in snap.tasks:
        groups.setdefault(task.task_name, []).append(task)
    icons = {"running": "🟢", "done": "⚪", "failed": "❌", "idle": "⚪"}
    priority = {"running": 0, "failed": 1, "done": 2, "idle": 3}
    rows = []
    idle_names: list[str] = []
    for items in groups.values():
        best = min(items, key=lambda t: priority.get(t.state, 9))
        enabled_count = sum(1 for t in items if t.enabled)
        if best.state == "idle" and not enabled_count:
            idle_names.append(items[0].label)
            continue
        rows.append((best, len(items), enabled_count))
    rows.sort(key=lambda r: priority.get(r[0].state, 9))
    enabled_total = sum(1 for t in snap.tasks if t.enabled)
    lines = [f"📋 任务列表（{len(groups)} 个任务 / {enabled_total} 个启用）", ""]
    for best, total, enabled_count in rows:
        state = TASK_STATE_LABELS.get(best.state, best.state)
        if best.state == "idle" and enabled_count:
            state = "待启动"
        instance_note = f" · {enabled_count}/{total} 实例启用" if total > 1 else ""
        detail = f" · {best.detail}" if best.detail else ""
        lines.append(f"{icons.get(best.state, '⚪')} {best.label}（{state}{instance_note}）{detail}")
    if idle_names:
        lines.append("")
        uniq_idle = list(dict.fromkeys(idle_names))
        lines.append("未启用：" + "、".join(uniq_idle[:6]))
    lines.append("只读展示，启动和改配置请在 MXU 里操作")
    return "\n".join(lines)


def report_card(report: dict[str, Any], title_prefix: str = "日报") -> str:
    days = int(report.get("days") or 1)
    current = report.get("current") or []
    totals = report.get("totals") or {}
    if not current and not totals.get("catches"):
        return f"📊 {title_prefix}\n\n这两天没有足够数据\n挂一轮后再查"
    last_day = current[-1]["day"] if current else util.now_local().strftime("%Y-%m-%d")
    day_label = last_day[5:] if days == 1 else f"{current[0]['day'][5:]}–{last_day[5:]}"
    lines = [f"📊 {day_label} {title_prefix}", ""]
    active_hours = totals.get("active_minutes", 0) / 60
    lines.append(
        f"活跃 {active_hours:.1f} 小时 · 上鱼 {totals.get('catches', 0)} · 稀有 {totals.get('gold', 0) + totals.get('purple', 0)}"
    )
    per_hour = report.get("per_hour") or 0
    delta = report.get("delta_pct")
    if delta is None:
        lines.append(f"时速 {per_hour:.1f} 条/时")
    else:
        sign = "+" if delta >= 0 else ""
        lines.append(f"时速 {per_hour:.1f} 条/时（较上期 {sign}{delta:.1f}%）")
    abnormal = totals.get("abnormal", 0)
    if abnormal:
        reasons: dict[str, int] = {}
        for day in current:
            for reason, count in (day.get("reasons") or {}).items():
                reasons[reason] = reasons.get(reason, 0) + int(count)
        detail = "、".join(f"{k} {v} 次" for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])[:3])
        lines.append(f"异常 {abnormal} 次" + (f"：{detail}" if detail else ""))
    else:
        lines.append("异常 0 次")
    if days > 1:
        best = max(current, key=lambda d: d["catches"]) if current else None
        if best and best["catches"]:
            lines.append(f"最高单日 {best['day'][5:]} 上鱼 {best['catches']} 条")
    return "\n".join(lines)


def daily_fishing_text(day, prev_day=None, title: str = "今日", profit=None) -> str:
    """某统计日的钓鱼摘要（图片版的精简版）。``title`` 可取 今日 / 昨日 / 日报。"""
    if getattr(day, "issue", ""):
        return f"{title} · {day.day:%m-%d} · {day.issue}"
    if not day.sessions:
        return f"🎣 {title} · {day.day:%m-%d}（06:00 起）\n\n{day.day:%m-%d} 没有钓鱼记录\n启动海岸钓鱼后再查"
    lines = [
        f"🎣 {title} · {day.day:%m-%d}（06:00 起）",
        "",
        f"上鱼 {day.catches} · 抛竿 {day.casts} · 命中 {_pct(day.hit_rate)} · 时速 {day.per_hour:.1f} 条/时",
        f"时长 {util.fmt_duration(day.minutes * 60)} · 场次 {len(day.sessions)} · 进食 {day.eats}",
        '品质 ' + _quality_line(day),
    ]
    top = day.top_fish(5)
    if top:
        lines.append("🐟 前五：" + "、".join(f"{name} {count}" for name, count, _ in top))
    gold_types = len(day.rare_fish("gold", 99))
    purple_types = len(day.rare_fish("purple", 99))
    if gold_types or purple_types:
        lines.append(f"💎 金 {gold_types} 种 · 紫 {purple_types} 种")
    radiant_total = sum(int(meta.get("radiant") or 0) for meta in day.fish.values())
    if radiant_total:
        detail = "、".join(
            f"{name} {meta['radiant']}"
            for name, meta in day.fish.items()
            if meta.get("radiant")
        )
        lines.append(f"✦ 焕彩 {radiant_total} 条" + (f"：{detail}" if detail else ""))
    profit_line = _profit_line(profit)
    if profit_line:
        lines.append(profit_line)
    if prev_day is not None and prev_day.catches:
        delta = (day.catches - prev_day.catches) / prev_day.catches * 100
        sign = "+" if delta >= 0 else ""
        compare = "较前日" if title != "今日" else "较昨日"
        lines.append(f"{compare} {prev_day.catches} 条 {sign}{delta:.1f}%")
    if day.abnormal:
        lines.append(f"⚠️ 异常场次 {day.abnormal} 次")
    return "\n".join(lines)


def round_text(round_stats, *, periodic=False) -> str:
    if getattr(round_stats, "issue", ""):
        if not getattr(round_stats, 'active', False):
            return '本轮 · ' + round_stats.issue
        return f"本轮 · 已跑 {util.fmt_duration(round_stats.elapsed_seconds)} · {round_stats.issue}"
    category = getattr(round_stats, "category", "fishing")
    active = getattr(round_stats, "active", False)
    finished = getattr(round_stats, "finished", False)
    if not active and not finished:
        return "⏱ 本轮\n\n当前没有任务在跑\n启动任务后再查"
    prefix = "本轮" if active else "上一轮"
    if category == "cooking":
        rounds = getattr(round_stats, "cooking_rounds", 0)
        lines = [
            f"🍳 {prefix} · {round_stats.label}",
            "",
            f"已跑 {util.fmt_duration(round_stats.elapsed_seconds)} · 已完成 {rounds} 轮烹饪",
        ]
        note = _note_line(round_stats)
        if note:
            lines.append(note)
        if not active:
            lines.append("这一轮已经结束")
        return "\n".join(lines)
    if category != "fishing":
        icon = {"cooking": "🍳", "assist": "🧭", "system": "🚪"}.get(category, "🤖")
        lines = [
            f"{icon} {prefix} · {round_stats.label}",
            "",
            f"已跑 {util.fmt_duration(round_stats.elapsed_seconds)}",
        ]
        note = _note_line(round_stats)
        if note:
            lines.append(note)
        if not active:
            lines.append("这一轮已经结束")
        return "\n".join(lines)
    gold, purple, _, _ = quality_counts(round_stats)
    if not active:
        # 刚结束的一轮：给最后一次成绩，而不是一句"没有任务在跑"
        lines = [
            f"🎣 上一轮 · {round_stats.label}",
            "",
            f"跑了 {util.fmt_duration(round_stats.elapsed_seconds)} · 上鱼 {round_stats.catches} · 抛竿 {round_stats.casts}",
            f"命中 {_pct(round_stats.hit_rate)} · 时速 {round_stats.per_hour:.1f} 条/时 · 金 {gold} / 紫 {purple}",
        ]
        if not periodic and round_stats.fish:
            top = "、".join(f"{name} {count}" for name, count in round_stats.fish[:5])
            lines.append(f"🐟 新增：{top}")
        radiant_line = _radiant_line(round_stats)
        if radiant_line:
            lines.append(radiant_line)
        profit_line = _profit_line(getattr(round_stats, "profit", None))
        if profit_line:
            lines.append(profit_line)
        lines.append("这一轮已经结束，开下一轮再看最新数据")
        return "\n".join(lines)
    lines = [
        f"🎣 本轮 · {round_stats.label}",
        "",
        f"已跑 {util.fmt_duration(round_stats.elapsed_seconds)} · 上鱼 {round_stats.catches} · 抛竿 {round_stats.casts}",
        f"命中 {_pct(round_stats.hit_rate)} · 时速 {round_stats.per_hour:.1f} 条/时 · 金 {gold} / 紫 {purple}",
    ]
    if not periodic and round_stats.fish:
        top = "、".join(f"{name} {count}" for name, count in round_stats.fish[:5])
        lines.append(f"🐟 本轮新增：{top}")
    radiant_line = _radiant_line(round_stats)
    if radiant_line:
        lines.append(radiant_line)
    profit_line = _profit_line(getattr(round_stats, "profit", None))
    if profit_line:
        lines.append(profit_line)
    lines.append("ℹ️ 数据来自 MaaPetit 账本")
    return "\n".join(lines)


def _profit_line(profit) -> str:
    if profit is None:
        return ""
    total = int(getattr(profit, "total", 0) or 0)
    if total <= 0:
        return ""
    per_hour = float(getattr(profit, "per_hour", 0) or 0)
    unpriced = int(getattr(profit, "unpriced", 0) or 0)
    text = f"💰 预估 ¥{total:,} · 时薪 ¥{per_hour:,.0f}"
    if unpriced:
        text += f"（{unpriced} 条未收录价格）"
    return text


def _radiant_line(round_stats) -> str:
    total = int(getattr(round_stats, "radiant", 0) or 0)
    if total <= 0:
        return ""
    names = getattr(round_stats, "radiant_fish", {}) or {}
    detail = "、".join(f"{name} {count}" for name, count in list(names.items())[:3])
    return f"✦ 焕彩 {total} 条" + (f"：{detail}" if detail else "")


def _note_line(round_stats) -> str:
    note = re.sub(r"\s+", " ", getattr(round_stats, "note", "") or "").strip()
    if not note:
        return ""
    return "最近：" + (note if len(note) <= 60 else note[:59] + "…")


def _pct(value) -> str:
    return f"{value:.1f}%" if value is not None else "—"


def alert_stopped(event: Event, label: str, snap: Snapshot | None = None) -> str:
    reason = event.message.strip()
    if len(reason) > 160:
        reason = reason[:159] + "…"
    lines = [f"⚠️ {label} 已停止", "", f"原因：{reason}"]
    if snap and snap.current is None and snap.today_minutes:
        lines.append(f"今天累计已跑 {util.fmt_duration(snap.today_minutes * 60)}")
    lines.append(f"时间 {event.at.strftime('%m-%d %H:%M')}")
    lines.append('发「日志」看详情')
    return "\n".join(lines)


def alert_host_exit(last_event: Event | None, session_minutes: float | None = None) -> str:
    lines = ["⚠️ MaaPetit 已退出", ""]
    if last_event:
        lines.append(f"最后事件 {last_event.time_text} {last_event.short(60)}")
    if session_minutes:
        lines.append(f"本次已跑 {util.fmt_duration(session_minutes * 60)}")
    lines.append("重新启动 MaaPetit 后会自动接上")
    return "\n".join(lines)


def alert_streak(label: str, count: int, last_error: str = "") -> str:
    lines = [f"⚠️ {label} 连续失败 {count} 次", ""]
    if last_error:
        lines.append(f"最近 {last_error}")
    lines.append("任务已停止，不再继续重试")
    lines.append('发「截图」看现场，或到 MXU 检查')
    return "\n".join(lines)


def alert_silent(label: str, minutes: int) -> str:
    return (
        f"😴 {label} 已 {minutes} 分钟没有进展\n\n"
        "可能卡在某个界面\n发「截图」看一眼，或发「日志 20」查最近事件"
    )


def alert_radiant(name: str, cast: int | None = None) -> str:
    """钓到焕彩个体的单独通知（用户指定文案）。"""
    suffix = f"（第 {cast} 竿）" if cast else ""
    return (
        f"🎉恭喜主人钓到了[焕彩]{name}*1！小MP会继续努力哒！"
        f"主人清理背包时注意不要清掉焕彩哦~{suffix}"
    )


def alert_completion(record: SessionRecord) -> str:
    category = task_category(record.action)
    lines = [f"✅ {action_label(record.action)} 已完成", "", f"用时 {util.fmt_duration(record.duration)}"]
    if category == "fishing":
        if not record.started_at:
            lines[-1] = '用时暂不可用'
        lines.append("发送「上轮」查看宿主账本成绩")
    elif category == "cooking":
        match = re.search(r"(?:共完成|已完成)\s*(\d+)\s*轮", record.summary or "")
        rounds = int(match.group(1)) if match else 0
        if rounds:
            lines.append(f"共完成 {rounds} 轮烹饪")
    else:
        note = re.sub(r"\s+", " ", record.summary or "").strip()
        if note:
            lines.append(note if len(note) <= 80 else note[:79] + "…")
    return "\n".join(lines)


def detail_hint(full_text: str) -> str:
    return full_text


def _task_icon(action: str) -> str:
    if "Fishing" in action or "fish" in action:
        return "🎣"
    if "Cook" in action:
        return "🍳"
    if "Exploration" in action:
        return "🧭"
    if "CloseGame" in action:
        return "🚪"
    return "🤖"


def session_from_event(event: Event, started_at: datetime | None = None) -> SessionRecord:
    return parse_session_summary(event.action, event.message, event.at, started_at)
