"""Read-only public GitHub release checks and bundled release history."""
import asyncio
from datetime import datetime
from pathlib import Path
import re
import sys
import time

import aiohttp

from .. import __version__

REPO = 'Aholefish/maapetit-qqbot'
RELEASES = f'https://github.com/{REPO}/releases'
API = f'https://api.github.com/repos/{REPO}/releases?per_page=100'
VERSION = re.compile(r'v?([0-9]+)\.([0-9]+)\.([0-9]+)(?:-?(alpha|beta|rc)\.?([0-9]+)?)?', re.I)


def version_key(tag):
    if not isinstance(tag, str) or len(tag) > 64:
        return None
    m = VERSION.fullmatch(tag)
    if not m:
        return None
    stage = {'alpha': 0, 'beta': 1, 'rc': 2, '': 3}[(m[4] or '').lower()]
    return int(m[1]), int(m[2]), int(m[3]), stage, int(m[5] or 0)


def history():
    root = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[3]
    try:
        text = (root/'CHANGELOG.md').read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        return []
    entries = []
    for block in re.split(r'^## +', text, flags=re.M):
        heading, _, notes = block.partition('\n')
        match = re.match(r'\[([^]]+)\]', heading)
        if match and version_key(match[1]) and notes.strip():
            entries.append(dict(version=match[1], title=heading.replace('[','').replace(']',''), notes=notes.strip()))
    return entries


def select_release(rows, current, channel=None):
    local = version_key(current)
    if not isinstance(rows, list) or not local:
        raise ValueError('invalid releases')
    if channel is None:
        channel = 'beta' if local[3] < 3 else 'stable'
    if channel not in ('beta', 'stable'):
        raise ValueError('invalid update channel')
    best = None
    for row in rows:
        if not isinstance(row, dict) or row.get('draft'):
            continue
        tag = row.get('tag_name')
        key = version_key(tag)
        if not key or (channel == 'stable' and (row.get('prerelease') or key[3] < 3)):
            continue
        if best is None or key > best[0]:
            best = key, row
    if not best:
        return dict(available=False, message='暂无适用的公开版本', url=RELEASES)
    key, row = best
    tag = row['tag_name']
    newer = key > local
    return dict(available=newer, latest=tag, url=f'{RELEASES}/tag/{tag}',
                notes=str(row.get('body') or '').strip()[:24000],
                message=f'发现新版本 {tag}' if newer else '未发现更高版本')


class UpdateChecker:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.cached = None
        self.last = 0

    def _result(self, channel):
        result = self.cached if 'error' in self.cached else select_release(self.cached['rows'], __version__, channel)
        return dict(result, checked=self.cached['checked'], channel=channel)

    async def check(self, force=False, channel=None):
        async with self.lock:
            ttl = 60 if force else 21600
            if self.cached and self.cached.get('error'):
                ttl = min(ttl, 300)
            if self.cached and time.monotonic()-self.last < ttl:
                return self._result(channel)
            try:
                headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'MaaPetitQQBot/'+__version__}
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), headers=headers) as session:
                    async with session.get(API, allow_redirects=False) as response:
                        if response.status != 200:
                            message = {403:'GitHub 限流或拒绝访问', 429:'GitHub 请求过于频繁',
                                       404:'GitHub 仓库不存在或未公开'}.get(response.status, f'GitHub 返回 HTTP {response.status}')
                            result = dict(error=True, message=message, url=RELEASES)
                        else:
                            rows = await response.json()
                            if not isinstance(rows, list):
                                raise ValueError('invalid release list')
                            result = dict(rows=rows)
            except (aiohttp.ClientError, OSError, ValueError, asyncio.TimeoutError):
                result = dict(error=True, message='无法读取 GitHub 发布信息，请检查网络后重试', url=RELEASES)
            self.last = time.monotonic()
            self.cached = dict(result, checked=datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
            return self._result(channel)
