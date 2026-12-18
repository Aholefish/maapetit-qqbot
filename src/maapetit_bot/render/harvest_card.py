from .charts import Card, BLUE, GRID, MUTED, FG, _font, font_bold
from ..sources.harvest import LABELS, number, species


def fmt(value, unit=''):
    return '未记录' if value is None else f'{value:,}{unit}'


def render_harvest(kind, totals):
    def get(key):
        return number(totals.get(key))

    label = LABELS[kind]
    total, days = get('total_catches'), get('active_days')
    card = Card(label+'总账', f'累计 {fmt(total, " 条")} · 活跃 {fmt(days, " 天")}', label+'统计')
    card.metrics([('累计收获', fmt(total))])
    seconds = get('total_duration_secs')
    duration = '未记录'
    if seconds is not None:
        h, m = divmod(int(seconds)//60, 60)
        duration = (f'{h} 小时 ' if h else '') + f'{m} 分钟'
    y = card.panel(296, '累计品质分布', '累计时长  '+duration)
    gold, purple, unknown = [get('total_'+k+'_catches') for k in ('gold_rarity', 'purple', 'unidentified')]
    normal = None if None in (total, gold, purple, unknown) else number(total-gold-purple-unknown)
    values = (gold, purple, normal, unknown)
    colors = ('#efba53', '#a289de', '#75b1ea', '#acb7cc')
    card.draw.rectangle((74, y+88, 1006, y+111), GRID)
    left = 74
    for i, (name, value, color) in enumerate(zip(('金品质', '紫品质', '普通', '未识别'), values, colors)):
        x = 74+i*236
        if normal is not None and total and value:
            right = 74+round(932*sum(values[:i+1])/total)
            if right > left:
                card.draw.rectangle((left, y+88, right-1, y+111), color)
            left = right
        card.draw.ellipse((x, y+134, x+16, y+150), color)
        card.text(x+26, y+142, name, 23, MUTED)
        percent = f'  {value/total:.1%}' if total and value is not None else ''
        card.text(x, y+181, fmt(value)+percent, 26, BLUE, True, width=219)
    for i, (name, field) in enumerate((('焕彩', 'total_radiant_catches'), ('新收录', 'total_new_catches'))):
        x = 74+i*478
        card.tint(x, y+217, 454, 55, ('#d9edff', '#e6e5ff', '#f0eaff'))
        card.text(x+227, y+244, name+'  '+fmt(get(field)), 25, BLUE, True, 'mm', 430)

    items = species(totals)
    rows = []
    pending = False
    for rank, (name, count) in enumerate(items[:60], 1):
        count = fmt(count)
        wide = _font(27).getlength(name)+font_bold(28).getlength(count) > 350
        entry = (rank, name, count, wide)
        if pending and not wide:
            rows[-1].append(entry)
            pending = False
        else:
            rows.append([entry])
            pending = not wide
    more = max(0, len(items)-60)
    y = card.panel(105+max(1, len(rows))*64+bool(more)*54, '累计物种排行', f'共 {len(items)} 种')
    if not rows:
        card.text(74, y+116, '暂无记录', 26, MUTED)
    for i, row in enumerate(rows):
        cy = y+115+i*64
        card.draw.line((74, cy-32, 1006, cy-32), GRID, 1)
        for j, (rank, name, count, wide) in enumerate(row):
            x = 74+j*484
            width = 932 if wide else 448
            cw = min(420, font_bold(28).getlength(count)+6)
            card.text(x, cy, f'{rank:02}', 23, MUTED)
            card.text(x+52, cy, name, 27, FG, width=width-cw-70)
            card.text(x+width, cy, count, 28, BLUE, True, 'rm', cw)
    if more:
        card.text(540, y+112+len(rows)*64, f'其余 {more} 种', 24, MUTED, anchor='mm')
    return card.finish()
