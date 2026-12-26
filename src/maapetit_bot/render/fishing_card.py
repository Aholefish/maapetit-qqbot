"""QQ 与控制台共用的钓鱼统计长图。"""
from __future__ import annotations

from ..sources.events import action_label
from .charts import BLUE, CLOUD, FG, GRID, MUTED, RAINBOW, SHINE, WIDTH, Card, _font

OUT_WIDTH = WIDTH
GOLD, PURPLE = '#935d19', '#7751ac'
TIERS = [('gold', '金品质', GOLD, '#fff3d8'), ('purple', '紫品质', PURPLE, '#f2edff'),
         ('', '白品质', MUTED, '#edf3f5')]


def render_radiant(png, name, cast, event):
    """按云朵蓝纪念卡版式完整嵌入宿主原图，不写入磁盘。"""
    import io
    from PIL import Image, ImageOps

    card = Card('', '', '')
    draw, text = card.draw, card.text
    draw.rounded_rectangle((708, 37, 1030, 89), 26, fill='white')
    text(869, 62, action_label(event.action) if event.action else '焕彩渔获', 24, BLUE, True, 'mm', width=290)
    text(50, 146, '恭喜主人钓到了', 34, FG, True)
    text(46, 227, '焕彩', 74, RAINBOW, True)
    text(224, 227, name + ' × 1', 68, FG, True, width=474)
    if cast:
        text(1026, 163, f'第 {cast} 竿', 27, BLUE, True, 'rm')
    text(1026, 236, event.at.strftime('%Y.%m.%d   %H:%M:%S'), 28, MUTED, False, 'rm')

    def star(x, y, r, color):
        draw.polygon([(x+dx*r/4, y+dy*r/4) for dx, dy in
                      ((0,-4),(1,-1),(4,0),(1,1),(0,4),(-1,1),(-4,0),(-1,-1))], fill=color)

    star(373, 137, 21, '#ad8be1')
    star(406, 153, 12, '#78b7d8')
    star(425, 125, 8, '#eda958')
    draw.rounded_rectangle((32, 295, 1048, 885), 28, fill='white', outline=GRID, width=2)
    with Image.open(io.BytesIO(png), formats=['PNG']) as src:
        photo = ImageOps.contain(src.convert('RGB'), (992, 558), Image.Resampling.LANCZOS)
        card.im.paste(photo, (540-photo.width//2, 588-photo.height//2))
    card.tint(45, 878, 990, 6, SHINE, 3)
    card.tint(34, 908, 1012, 99, SHINE, 26)
    star(83, 958, 21, RAINBOW[1])
    text(126, 957, '小MP会继续努力哒！主人清理背包时注意不要清掉焕彩哦~', 30, FG, True, width=888)
    out = io.BytesIO()
    card.im.save(out, 'PNG')
    return out.getvalue()


def _fmt_rate(value):
    return '—' if value is None else f'{value:.1f}%'


def _split_fish(fish):
    """焕彩是原品质的子集，单列明细，不重复计入总数。"""
    groups = {'radiant': [], 'gold': [], 'purple': [], '': []}
    for name, meta in fish.items():
        count = int(meta.get('count') or 0)
        radiant = int(meta.get('radiant') or meta.get('radiant_count') or 0)
        if radiant:
            groups['radiant'].append((name, radiant, radiant))
        key = meta.get('rarity')
        groups[key if key in ('gold', 'purple') else ''].append((name, count, radiant))
    for rows in groups.values():
        rows.sort(key=lambda row: -row[1])
    return groups


def _metrics(card, stats, speed, label='时速 · 条/时'):
    hit = stats.catches * 100 / stats.casts if stats.casts and stats.catches <= stats.casts else None
    card.metrics([('上鱼', f'{stats.catches:,}'), ('抛竿', f'{stats.casts:,}'),
                  ('命中率', _fmt_rate(hit)), (label, speed)])


def _quality(card, stats, counts, special):
    total = stats.catches
    if not total:
        return
    if sum(counts) != total:
        _notes(card, ['账本鱼种数量与上鱼总数冲突，暂不计算品质占比。'])
        return
    colors = ['#ecae44', '#9774d9', '#8ab4be', '#cedbdc']
    note = f'空竿 {max(0, stats.casts-total):,} 次'
    if not special:
        note += '   ·   暂无焕彩'
    y = card.panel(218, '品质分布', note)
    left, seen = 64, 0
    for i, (name, count, color) in enumerate(zip(('金品质', '紫品质', '白品质', '未识别'), counts, colors)):
        seen += count
        right = 64 + round(950 * seen / sum(counts))
        if right > left:
            card.draw.rectangle((left, y+87, right-1, y+104), color)
        left = right
        x = 65 + 241*i
        card.draw.ellipse((x, y+131, x+17, y+148), color)
        card.text(x+28, y+139, name, 25, MUTED)
        card.text(x, y+179, f'{count:,}  ·  {count/total:.1%}', 27, BLUE, True, width=225)


def _rows(items, compact):
    rows = []
    for name, count, radiant in items:
        limit = 184 if radiant else 300
        wide = not compact or _font(29).getlength(name) > limit or count > 99999 or radiant > 999
        if wide or not rows or len(rows[-1]) == 2 or rows[-1][0][3]:
            rows.append([])
        rows[-1].append((name, count, radiant, wide))
    return rows


def _pairs(card, y, rows, step):
    for i, row in enumerate(rows):
        cy = y + step*i
        if len(row) == 2:
            card.draw.line((540, cy-15, 540, cy+15), GRID, 2)
        for j, (name, count, radiant, wide) in enumerate(row):
            x = 81 + 485*j
            right = 990 if wide else x+431
            name_width = 650 if wide else 300
            if radiant:
                left = 562 if wide else x+193
                width = 172 if wide else 124
                name_width = left-x-10
                card.tint(left, cy-19, width, 39, SHINE, 15)
                card.text(left+width//2, cy, f'焕彩 ×{radiant}', 22 if wide else 20, RAINBOW, True, 'mm', width-8)
            card.text(x, cy, name, 29 if wide else 27, FG, width=name_width)
            card.text(right, cy, f'×{count:,}', 28, BLUE, True, 'rm', 240 if wide else 105)


def _harvest(card, stats, fish):
    groups = _split_fish(fish)
    listed = sum(n for key, items in groups.items() if key != 'radiant' for _, n, _ in items)
    missing = max(0, stats.catches - listed)
    from ..sources.stats import quality_counts
    counts = quality_counts(stats, fish)
    radiant = groups['radiant']
    detailed = sum(n for _, n, _ in radiant)
    special = max(detailed, getattr(stats, 'radiant', 0) or 0)
    if special:
        if special > detailed:
            radiant.append(('未记录鱼种', special-detailed, 0))
        height = 94 + 51*((len(radiant)+2)//3)
        y = card.panel(height)
        card.tint(50, y+12, 980, height-24, SHINE, 19)
        card.text(80, y+47, '焕彩', 33, RAINBOW, True)
        card.text(984, y+47, f'共 {special:,} 条   ·   已计入原品质', 24, MUTED, anchor='rm')
        for j, (name, count, _) in enumerate(radiant):
            card.text(80+312*(j%3), y+94+51*(j//3), f'{name} ×{count}', 26, FG, True, width=300)
    compact = len(fish) > 10
    step = 55 if compact else 64
    sections = [(label, color, bg, _rows(groups[key], compact)) for key, label, color, bg in TIERS if groups[key]]
    height = sum(86 + step*len(rows) for _, _, _, rows in sections)
    note = f'{len(fish)} 种   ·   共 {stats.catches:,} 条' if fish else ''
    if not special and fish:
        note += '   ·   暂无焕彩'
    if missing:
        note = f'{note}   另有 {missing:,} 条未记录鱼种'.strip()
    _quality(card, stats, counts, special)
    y = card.panel(98+height if sections else 150, '渔获明细', note) + 90
    if not sections:
        card.text(68, y+13, '暂无鱼种明细' if stats.catches else '暂无渔获', 28, MUTED)
    for label, color, bg, rows in sections:
        entries = [item for row in rows for item in row]
        card.draw.rounded_rectangle((60, y, 1020, y+56), 14, bg)
        card.text(78, y+27, label, 28, color, True)
        card.text(1002, y+27, f'{len(entries)} 种   ·   {sum(item[1] for item in entries):,} 条', 26, BLUE, True, 'rm', 620)
        _pairs(card, y+93, rows, step)
        y += 86 + step*len(rows)


def _profit(card, profit):
    if profit is None:
        return
    version = getattr(profit, 'table_version', '')
    y = card.panel(392, '收益估算', '生鱼直卖' + (f'   /   价格表 v{version}' if version else ''))
    card.tint(67, y+93, 946, 112, CLOUD)
    for x, label, value in [(97, '预估总值', profit.total), (565, '每小时收益', profit.per_hour)]:
        card.text(x, y+148, label, 25, FG)
        card.text(x+398, y+148, f'¥{value:,.0f}', 40, BLUE, True, 'rm', 260)
    for i, (key, name, color, _) in enumerate(TIERS):
        x = 76 + i*319
        value = profit.by_rarity.get(key, 0)
        share = f'{value/profit.total:.1%}' if profit.total else '—'
        card.text(x, y+250, f'{name}  计价 {profit.counts.get(key, 0):,} 条', 24, color, width=294)
        card.text(x, y+294, f'¥{value:,}   ·   {share}', 28, BLUE, True, width=294)
    weights = ' / '.join(f'{w:.0%}' for w in profit.weights)
    card.text(74, y+350, f'计价 {profit.priced:,} 条  ·  未收录 {profit.unpriced:,} 条  ·  一至三星权重 {weights}  ·  分项独立取整', 23, MUTED, width=939)


def _table(card, title, note, columns, rows):
    if not rows:
        return
    y = card.panel(161 + 58*len(rows), title, note)
    card.draw.rounded_rectangle((58, y+85, 1022, y+137), 12, '#edf2fa')
    for i, row in enumerate([[name for name, _ in columns], *rows]):
        x = 60
        for value, (_, width) in zip(row, columns):
            color = {'异常': '#b63a49', '正常': BLUE}.get(value, BLUE if i else MUTED)
            card.text(x+width/2, y+110+i*58, value, 27 if i else 25, color, anchor='mm', width=width-12)
            x += width


def _notes(card, lines):
    if lines:
        y = card.panel(44+46*len(lines))
        for i, line in enumerate(lines):
            card.text(68, y+44+46*i, line, 27, MUTED, width=944)


def render_fishing_day(day, series=None, cumulative=None, prev_day=None, title='今日钓鱼统计', profit=None) -> bytes:
    card = Card(title, f'{day.day:%Y-%m-%d} 06:00 起   ·   {len(day.sessions)} 场   ·   {day.minutes:.0f} 分钟')
    _metrics(card, day, f'{day.per_hour:.1f}' if day.minutes > 3 else '—')
    _profit(card, profit)
    _harvest(card, day, day.fish)
    _table(card, '分模式表现', '', [('模式', 310), ('场次', 105), ('分钟', 130), ('抛竿', 130), ('上鱼', 130), ('命中率', 155)],
           [(m.label, m.sessions, f'{m.minutes:.0f}', m.casts, m.catches, _fmt_rate(m.hit_rate)) for m in day.modes])
    rows = []
    for s in day.sessions[-6:]:
        start = s.started_at.strftime('%H:%M') if s.started_at else '—'
        end = s.ended_at.strftime('%H:%M') if s.ended_at else '—'
        hit = s.catches * 100 / s.casts if s.casts and s.action != 'MaaPetit_Exploration' else None
        rows.append((f'{start}–{end}', action_label(s.action), f'{s.duration.total_seconds()/60:.0f}',
                     s.casts, s.catches, _fmt_rate(hit), '异常' if s.abnormal else '正常'))
    _table(card, '场次明细', f'最近 {len(rows)} 场  /  共 {len(day.sessions)} 场',
           [('时段', 190), ('模式', 218), ('分钟', 104), ('抛竿', 104), ('上鱼', 104), ('命中率', 140), ('状态', 100)], rows)
    card.plot(series)
    lines = []
    if prev_day and prev_day.catches:
        compare = '较昨日' if '今日' in title else '较前日'
        lines.append(f'{compare}（{prev_day.catches:,} 条）  {day.catches/prev_day.catches-1:+.1%}')
    if cumulative:
        lines.append(f'累计 {cumulative.catches:,} 条   ·   活跃 {cumulative.active_days} 天   ·   最佳 {cumulative.best_per_hour:.1f} 条/时')
    _notes(card, lines)
    return card.finish()


def render_round(round_stats, fish_meta=None, profit=None, *, screenshot=None) -> bytes:
    return _render_round(round_stats, fish_meta, profit, round_stats.finished, screenshot)


def render_prev_round(round_stats, fish_meta=None, profit=None) -> bytes:
    return _render_round(round_stats, fish_meta, profit, True)


def _render_round(stats, fish_meta, profit, finished, screenshot=None):
    title = '上一轮钓鱼统计' if finished else '本轮钓鱼统计'
    if not finished and not stats.active and not stats.catches:
        return Card(title, '当前没有进行中的钓鱼任务').finish()
    start = stats.started_at.strftime('%m-%d %H:%M') if stats.started_at else '—'
    hours, minutes = divmod(int(stats.elapsed_seconds // 60), 60)
    card = Card(title, f'{stats.label or "钓鱼任务"}   ·   {start} 开始   ·   {hours}小时{minutes:02d}分钟')
    _metrics(card, stats, f'{stats.per_hour:.1f}' if stats.elapsed_seconds > 36 else '—')
    meta = fish_meta or stats.fish_meta
    fish = {name: dict(meta.get(name, {}), count=count) for name, count in stats.fish}
    for name, count in stats.radiant_fish.items():
        if name in fish:
            fish[name]['radiant'] = count
    _profit(card, profit if profit is not None else stats.profit)
    _harvest(card, stats, fish)
    if screenshot:
        try:
            card.screenshot(screenshot)
        except (OSError, ValueError):
            _notes(card, ['全屏画面解码失败，本次仅显示统计。'])
    return card.finish()


def render_fishing_total(stats, days=None, profit=None, *, modes=()) -> bytes:
    first = stats.first_recorded_at
    period = f'自 {first:%Y-%m-%d} 起' if first else '全部记录'
    card = Card('钓鱼总账', f'{period}   ·   活跃 {stats.active_days} 天   ·   {stats.hours:,.1f} 小时')
    _metrics(card, stats, f'{stats.best_per_hour:.1f}', '最佳 · 条/时')
    fish = {f.name: dict(count=f.count, rarity=f.rarity, radiant=f.radiant) for f in stats.fish}
    _profit(card, profit)
    _harvest(card, stats, fish)
    note = '' if sum(count for _, count in modes) == stats.catches else '仅统计宿主保留的场次明细'
    _table(card, '分模式表现', note, [('模式', 460), ('上鱼', 230), ('占总渔获', 270)],
           [(name, count, _fmt_rate(count * 100 / stats.catches if stats.catches else None))
            for name, count in modes])
    card.plot(days)
    lines = [f'共 {stats.sessions:,} 轮   ·   完成 {stats.completed_sessions:,} 轮   ·   平均 {stats.avg_per_hour:.1f} 条/时',
             f'进食 {stats.eats:,} 次   ·   断线 {stats.escaped:,} 次   ·   超时 {stats.timeouts:,} 次']
    if getattr(stats, 'account_label', ''):
        lines.append(f'账号  {stats.account_label}')
    _notes(card, lines)
    return card.finish()
