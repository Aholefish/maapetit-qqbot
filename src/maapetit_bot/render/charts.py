"""云朵蓝统计卡片与周报。"""
from __future__ import annotations

import io
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont

WIDTH = 1080
BG, FG, MUTED, GRID = '#f6f7fb', '#354463', '#63708a', '#e8ebf4'
BLUE = '#376EB6'
CLOUD = ('#d9edff', '#e6e5ff', '#f0eaff')
RAINBOW = ('#b23870', '#8941ae', '#385fb7', '#107a87', '#a26021')
SHINE = ('#ffe4f1', '#efe5ff', '#e2efff', '#def7f4', '#fff2d9')


@lru_cache(maxsize=64)
def _load(size, bold=False):
    names = ['msyh.ttc', 'msyhbd.ttc', 'Deng.ttf', 'simhei.ttf']
    if bold:
        names[:2] = names[1::-1]
    paths = [Path('C:/Windows/Fonts') / name for name in names]
    paths += [Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
              Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc'), Path('/System/Library/Fonts/PingFang.ttc')]
    for path in paths:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _font(size):
    return _load(size)


def font_bold(size):
    return _load(size, True)


def _gradient(width, height, colors):
    row = Image.new('RGB', (len(colors), 1))
    row.putdata([ImageColor.getrgb(c) for c in colors])
    return row.resize((width, height), Image.Resampling.BILINEAR)


@lru_cache(maxsize=1)
def _header():
    canvas = _gradient(WIDTH, 530, CLOUD)
    canvas.paste(BG, (0, 0, *canvas.size), Image.linear_gradient('L').resize(canvas.size))
    with Image.open(Path(__file__).resolve().parents[1] / 'assets/avatar.png') as src:
        avatar = src.resize((59, 59), Image.Resampling.LANCZOS)
    canvas.paste(avatar, (48, 33), avatar)
    return canvas


class Card:
    def __init__(self, title, subtitle, badge='钓鱼统计'):
        self.badge = badge
        self.im = Image.new('RGB', (WIDTH, 1024), BG)
        self.draw = ImageDraw.Draw(self.im)
        self.im.paste(_header())
        self.y = 207
        self.text(124, 62, 'MaaPetit', 28, FG, True)
        self.text(1025, 63, self.badge, 24, MUTED, anchor='rm')
        self.text(48, 148, title, 48, FG, True, width=410)
        self.text(1026, 155, subtitle, 25, MUTED, anchor='rm', width=550)

    def text(self, x, y, value, size=28, color=FG, bold=False, anchor='lm', width=None):
        value = str(value)
        font = _load(size, bold)
        if width:
            while size > 18 and font.getlength(value) > width:
                size -= 1
                font = _load(size, bold)
            if font.getlength(value) > width:
                while value and font.getlength(value+'…') > width:
                    value = value[:-1]
                value += '…'
        if isinstance(color, tuple) and value:
            left, top, right, bottom = self.draw.textbbox((x, y), value, font=font, anchor=anchor)
            mask = Image.new('L', (right-left, bottom-top))
            ImageDraw.Draw(mask).text((x-left, y-top), value, 255, font=font, anchor=anchor)
            self.im.paste(_gradient(*mask.size, color), (left, top), mask)
        else:
            self.draw.text((x, y), value, font=font, fill=color, anchor=anchor)

    def tint(self, x, y, w, h, colors, radius=17):
        mask = Image.new('L', (w, h))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w-1, h-1), radius, 255)
        self.im.paste(_gradient(w, h, colors), (x, y), mask)

    def panel(self, height, title='', note='', color='white'):
        top = self.y
        self.y += height+19
        if self.y+100 > self.im.height:
            grown = Image.new('RGB', (WIDTH, max(self.y+128, self.im.height*3//2)), BG)
            grown.paste(self.im)
            self.im, self.draw = grown, ImageDraw.Draw(grown)
        self.draw.rounded_rectangle((36, top, 1044, top+height), 27, color)
        if title:
            self.text(73, top+49, title, 33, FG, True, width=354)
            self.text(1006, top+50, note, 24, MUTED, anchor='rm', width=560)
        return top

    def metrics(self, items):
        y = self.panel(160)
        step = 1008/len(items)
        for i, (label, value) in enumerate(items):
            x = round(36+step*(i+.5))
            self.text(x, y+44, label, 26, MUTED, anchor='mm', width=step-20)
            self.text(x, y+105, value, 47, BLUE, True, 'mm', step-22)

    def plot(self, days, rate=False):
        if not days:
            return
        values = [d.get('per_hour' if rate else 'catches') for d in days]
        peak = max((v for v in values if v is not None), default=0)
        y = self.panel(395, '每小时上鱼' if rate else '每日上鱼', '条 / 时' if rate else '条')
        base, step = y+316, 926/len(days)
        for i in range(4):
            self.draw.line((78, base-i*61, 1002, base-i*61), GRID, 2)
        last = None
        points = []
        for i, (row, v) in enumerate(zip(days, values)):
            x = round(77+step*(i+.5))
            day = str(row.get('day', ''))
            self.text(x, base+39, day[-5:].replace('-', '/'), 24, MUTED, anchor='mm', width=step-4)
            if v is None:
                self.text(x, base-24, '—', 24, MUTED, anchor='mm')
                last = None
                continue
            top = base-round(181*v/max(peak, 1))
            if rate:
                if last and _adjacent(last[2], day):
                    self.draw.line((last[0], last[1], x, top), '#8185df', 6)
                last = (x, top, day)
            elif v:
                w = min(33, step*.26)
                self.draw.rounded_rectangle((x-w, top, x+w, base), min(12, (base-top)//2), BLUE if v == peak else '#96c4f1')
            points.append((x, top, v))
        for i, (x, top, v) in enumerate(points):
            label_y = top-30
            if rate:
                self.draw.ellipse((x-9, top-9, x+9, top+9), 'white', '#706bd0', 5)
                if top <= base-55 and top-min(p[1] for p in points[max(0,i-1):i+2]) > 44:
                    label_y = top+32
            self.draw.rounded_rectangle((x-step*.38, label_y-17, x+step*.38, label_y+17), 10, 'white')
            self.text(x, label_y, f'{v:.1f}' if rate else f'{v:,}', 27, BLUE, True, 'mm', step*.76)

    def screenshot(self, jpeg):
        with Image.open(io.BytesIO(jpeg)) as src:
            frame = src.convert('RGB').resize((944, max(1, round(src.height*944/src.width))), Image.Resampling.LANCZOS)
        y = self.panel(frame.height+116, '运行截图', '桌面全屏')
        self.im.paste(frame, (68, y+86))

    def finish(self):
        self.text(48, self.y+20, 'MaaPetit  /  '+self.badge, 23, MUTED)
        self.text(1032, self.y+20, f'生成于 {datetime.now():%m-%d %H:%M}', 23, MUTED, anchor='rm')
        out = io.BytesIO()
        self.im.crop((0, 0, WIDTH, self.y+68)).save(out, 'PNG')
        return out.getvalue()


def _adjacent(a, b):
    try:
        return (date.fromisoformat(b)-date.fromisoformat(a)).days == 1
    except ValueError:
        return False


def render_trend(days, title='钓鱼周报') -> bytes:
    if not days:
        return render_placeholder('暂无数据')
    period = f"{days[0]['day']}   —   {days[-1]['day']}  ·  {len(days)} 天"
    card = Card('钓鱼周报' if title == '近 7 个统计日 · 钓鱼周报' else title, period)
    catches = [int(row.get('catches') or 0) for row in days]
    casts = f"{sum(d['casts'] for d in days):,}" if all(d.get('casts') is not None for d in days) else '—'
    card.metrics([('上鱼总数', f'{sum(catches):,}'), ('单日最高', f'{max(catches):,}'), ('累计抛竿', casts)])
    card.plot(days)
    card.plot(days, rate=True)
    return card.finish()


def render_placeholder(text):
    card = Card('钓鱼统计', '')
    y = card.panel(112)
    card.text(540, y+56, text, 29, MUTED, anchor='mm', width=944)
    return card.finish()
