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

LIMIT = 5 * 1024 * 1024


def as_jpeg(data, compact=False):
    with Image.open(io.BytesIO(data)) as src:
        frame = src.convert('RGB')
    budget = 512 * 1024 if compact else 1024 * 1024
    sizes = [(1600, 80), (1280, 75), (960, 70), (640, 65)]
    if not compact:
        sizes.insert(0, (2560, 90))
    for side, quality in sizes:
        frame.thumbnail((side, side), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        frame.save(out, 'JPEG', quality=quality)
        if out.tell() <= budget:
            return out.getvalue()
    raise ValueError('焕彩图片压缩后仍超出上传预算')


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

    def _find(self, stream, event, root, window, used):
        root = root.resolve()
        if not root.is_dir():
            return None
        checked = set()
        for name in _hints(stream, event):
            checked.add(name)
            found = _read(root, root/name, used)
            if found:
                return found
        start = event.at.timestamp()
        matches = []
        for path in root.glob('*.png'):
            if path.name in checked or '..' in path.name or path in used:
                continue
            try:
                times = [path.stat().st_mtime]
            except OSError:
                continue
            if re.fullmatch(r'\d{8}-\d{6}-\d{6}-[a-fA-F0-9]{8}\.png', path.name):
                try:
                    times.append(datetime.strptime(path.name[:22], '%Y%m%d-%H%M%S-%f').timestamp())
                except (ValueError, OverflowError, OSError):
                    pass
            valid = [t for t in times if start-1 <= t <= start+window]
            if valid:
                matches.append((max(valid), path))
        for _, path in sorted(matches, reverse=True):
            found = _read(root, path, used)
            if found:
                return found
        return None

    async def locate(self, stream, event, cfg):
        window = max(500, min(10000, cfg.radiant_screenshot_wait_ms))/1000
        root = stream.hub.path(cfg.radiant_screenshot_dir.strip() or 'config/fishing_screenshots')
        end = time.monotonic()+window
        while (remaining := end-time.monotonic()) > 0:
            try:
                result = await asyncio.wait_for(asyncio.to_thread(
                    self._find, stream, event, root, window, self.used.copy()), remaining)
            except (TimeoutError, OSError, RuntimeError):
                return None
            if result and result[0] not in self.used:
                self.used.add(result[0])
                return result[1]
            await asyncio.sleep(max(0, min(.17, end-time.monotonic())))
        return None
