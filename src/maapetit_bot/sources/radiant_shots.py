"""Read-only association of host PNGs with radiant catch events."""
import asyncio
import io
import json
import re
import time
from datetime import datetime
from pathlib import Path

from PIL import Image
from .events import radiant_filename, _parse_time


def _hints(stream, event):
    hints = []
    for item in list(stream.ring):
        if event.pid and item.pid == event.pid and abs(item.at.timestamp()-event.at.timestamp()) <= 5:
            name = radiant_filename(item.message)
            if name:
                hints.append(name)
    # The main poller awaits alerts: peek at newly appended lines without moving its cursor.
    if event.pid and event.source_file and Path(event.source_file).name == event.source_file:
        try:
            path = stream.messages_dir / event.source_file
            with path.open('rb') as f:
                f.seek(max(0, path.stat().st_size-65536))
                lines = f.read(65536).splitlines()
            for line in lines:
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict) or str(row.get('pid')) != str(event.pid):
                        continue
                    name = radiant_filename(str(row.get('message', '')))
                    at = _parse_time(row.get('timestamp')) if name else None
                    if at and abs(at.timestamp()-event.at.timestamp()) <= 5:
                        hints.append(name)
                except (ValueError, TypeError):
                    continue
        except OSError:
            pass
    return reversed(hints)


def _read(root, path, used):
    try:
        resolved = path.resolve(strict=True)
        if resolved.parent != root or resolved in used or not resolved.is_file() or resolved.suffix.lower() != '.png':
            return None
        data = resolved.read_bytes()
        with Image.open(io.BytesIO(data), formats=['PNG']) as image:
            if min(image.size) < 1 or image.width*image.height > 40_000_000:
                return None
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
        return resolved, data
    except (OSError, ValueError, RuntimeError, SyntaxError, Image.DecompressionBombError):
        return None


class RadiantScreenshotLocator:
    def __init__(self):
        self.used = set()

    def _find(self, stream, event, roots, window, used):
        roots = [root for root in roots if root.is_dir()]
        if not roots:
            return None, '截图目录不存在'
        hints = set(_hints(stream, event)) - {p.name for p in used}
        if len(hints) > 1:
            return None, '同一时段存在多个保存记录'
        if hints:
            name = next(iter(hints))
            for root in roots:
                found = _read(root, root/name, used)
                if found:
                    return found, '保存记录'
            return None, '保存记录对应 PNG 缺失或尚不可读'
        for root in roots:
            matches = self._matches(root, event.at.timestamp(), window, used)
            if len(matches) > 1:
                return None, '同一时段有多张候选图，无法唯一匹配'
            if matches:
                return _read(root, matches[0], used), '时间匹配'
        return None, '时间窗口内无匹配 PNG'

    @staticmethod
    def _matches(root, start, window, used):
        matches = []
        for path in root.glob('*.png'):
            if '..' in path.name or path in used:
                continue
            try:
                times = [path.stat().st_mtime]
            except OSError:
                continue
            if re.fullmatch(r'\d{8}-\d{6}-\d{6}-[a-fA-F0-9]{8}\.png', path.name):
                try:
                    times = [datetime.strptime(path.name[:22], '%Y%m%d-%H%M%S-%f').timestamp()]
                except (ValueError, OverflowError, OSError):
                    pass
            valid = [t for t in times if start-1 <= t <= start+window]
            if valid:
                matches.append(path)
        return matches

    detail = ''

    async def locate(self, stream, event, cfg):
        window = max(500, min(10000, cfg.radiant_screenshot_wait_ms))/1000
        self.detail = '查找宿主截图超时'
        dirs = (cfg.radiant_screenshot_dir.strip(), 'screenshots/fishing', 'config/fishing_screenshots')
        roots = list(dict.fromkeys(stream.hub.path(d).resolve() for d in dirs if d))
        end = time.monotonic()+window
        while (remaining := end-time.monotonic()) > 0:
            try:
                result, reason = await asyncio.wait_for(asyncio.to_thread(
                    self._find, stream, event, roots, window, self.used.copy()), remaining)
            except TimeoutError:
                return None
            except (OSError, RuntimeError) as exc:
                self.detail = f'截图目录读取失败：{type(exc).__name__}'
                return None
            if result and result[0] not in self.used:
                self.used.add(result[0])
                self.detail = f'{reason} {result[0]}'
                return result[1]
            self.detail = '匹配 PNG 损坏或未写完' if reason == '时间匹配' else reason
            await asyncio.sleep(max(0, min(.17, end-time.monotonic())))
        return None
