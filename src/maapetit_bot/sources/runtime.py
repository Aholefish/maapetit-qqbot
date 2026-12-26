"""Read desktop runner lifecycle and completed run IDs, never gameplay diagnostics."""
from dataclasses import dataclass
from datetime import datetime
import json
import re


@dataclass(frozen=True)
class Runtime:
    phase: str = 'unknown'
    start: float = 0
    finish: float = 0
    outcome: str = ''
    ids: tuple = ()
    paused: bool = False
    entries: tuple[str, ...] = ()
    assist_only: bool = False


ASSIST_INSTANCE = 'maapetit-exploration'


def _assist_entry(entry):
    return entry == 'MaaPetit_Exploration' or entry.startswith('MaaPetit_Assist_')


def parse_runtime(text, rows, born, now):
    # Host log timestamps use local time and have only second precision.
    if not born or not isinstance(rows, list) or not text.endswith('\n'):
        return Runtime()
    start = submitted = finished = ready = 0
    ids = ()
    paused = False
    overlapping = stopping = False
    instance, expected, entries = '', 0, []
    for line in text.splitlines():
        if not any(tag in line for tag in ('[App]', '[Task]', '[MAA]')):
            continue
        try:
            stamp = datetime.fromisoformat(line[:19]).timestamp()
        except ValueError:
            continue
        if stamp < int(born) or stamp > now + 1:
            continue
        kind = re.search(r'\[App\] .*state-changed.*kind:\s*([\w-]+)\s*$', line)
        kind = kind[1] if kind else ''
        # 只读顶层任务入口；pipelineOverride 中也会出现辅助动作名称。
        launch = re.search(r'\[MAA\]\s+启动任务,\s*实例:\s*([^, ]+)\s*,\s*任务数:\s*(\d+)', line)
        if launch:
            instance, expected, entries = launch[1], int(launch[2]), []
            if not start or finished or submitted:
                start, ids, submitted, finished = stamp, (), 0, 0
                paused = stopping = overlapping = False
            continue
        entry = re.search(r'\[MAA\]\s+任务\[(\d+)\]:\s*entry=([\w-]+)', line)
        if entry and not submitted:
            if int(entry[1]) == 0:
                entries = []
            entries.append(entry[2])
            continue
        if '[App] 加载完成, 项目: MaaPetit' in line and stamp - born < 120:
            ready = stamp
        if kind in ('preparing', 'resource-loading') or ('[Task]' in line and '开始执行任务, 数量:' in line):
            # A new explicit lifecycle boundary supersedes an older run whose
            # terminal marker was lost during log rotation/truncation.
            if not start or finished or submitted:
                instance, expected, entries = '', 0, []
                start, ids, submitted, finished = stamp, (), 0, 0
                paused = stopping = overlapping = False
        elif '[MAA] 任务已提交' in line or ('[Task]' in line and '任务已提交' in line):
            match = re.search(r'(?:task_ids|taskIds):\s*\[([\d, ]+)\]\s*$', line)
            if not match:
                return Runtime()
            new_ids = tuple(map(int, match[1].split(',')))
            if submitted and not finished and new_ids != ids:
                overlapping = True
            if finished or not start:
                start = stamp
            ids, submitted, finished = new_ids, stamp, 0
        elif kind in ('task-progress', 'running', 'paused', 'stopping'):
            if finished or not start:
                start, ids, finished = stamp, (), 0
            submitted = stamp
            if kind == 'stopping':
                stopping, paused = True, False
            elif kind == 'paused':
                paused = True
            elif kind in ('task-progress', 'running'):
                paused = False
        elif kind and kind.startswith(('run-', 'task-')) and kind != 'run-finished':
            # A new lifecycle marker must never leave an old idle state actionable.
            if not start or finished:
                ready, finished, start, ids, submitted = 0, 0, 0, (), 0
        elif kind == 'run-finished':
            instance, expected, entries = '', 0, []
            finished = stamp
            stopping = paused = False
    if overlapping:
        return Runtime()
    if start and not finished:
        if expected and len(entries) != expected:
            return Runtime()
        assist = bool(entries) and all(_assist_entry(e) for e in entries)
        if instance and (instance == ASSIST_INSTANCE) != assist:
            return Runtime()
        if not entries and submitted and not ids:
            return Runtime()
        phase = 'stopping' if stopping else ('running' if submitted else 'preparing')
        return Runtime(phase, start, ids=ids, paused=paused, entries=tuple(entries), assist_only=assist)
    if finished:
        if any((r.get('startedAt') or 0) / 1000 > finished + 1 for r in rows):
            return Runtime()
        for row in sorted(rows, key=lambda x: x['finishedAt'] or 0, reverse=True):
            end = row['finishedAt'] / 1000
            begin = row['startedAt'] / 1000
            if not (born <= begin <= end <= now + 1 and -1 <= finished - end <= 10):
                continue
            if start and not begin - 2 <= start <= end:
                continue
            if ids and not set(ids).issuperset(t[0] for t in row['tasks']):
                continue
            if ids and not row['tasks']:
                continue
            if row.get('instance') == ASSIST_INSTANCE:
                return Runtime('idle', begin, end, ids=ids, assist_only=True)
            if row['outcome'] in ('completed', 'stopped', 'failed'):
                return Runtime('idle', begin, end, row['outcome'], ids)
        return Runtime()
    if ready and now - ready >= 2 and not any((r.get('startedAt') or 0) >= born * 1000 for r in rows):
        return Runtime('idle')
    return Runtime()


def failed_runs_since(hub, since, now):
    """只用于历史告警。重启后仍可读取旧轮次，绝不用于启停门禁。"""
    rows = json.loads(hub.path('config', 'runs.json').read_bytes())
    if not isinstance(rows, list):
        raise ValueError('invalid runs')
    result = []
    for row in rows:
        if not isinstance(row, dict) or row.get('outcome') != 'failed' or row.get('instance') == ASSIST_INSTANCE:
            continue
        try:
            start, end = row['startedAt'] / 1000, row['finishedAt'] / 1000
            if 0 < start <= end and since < end <= now:
                result.append(Runtime('idle', start, end, 'failed',
                                      tuple(t[0] for t in row.get('tasks', []) if t)))
        except (KeyError, TypeError, IndexError, OverflowError):
            continue
    return sorted(result, key=lambda r: r.finish)


def read_runtime(hub, proc, now):
    path = hub.path('debug', 'client-main.log')
    try:
        born = getattr(proc, 'started_at', None)
        if not born:
            return Runtime()
        with path.open('rb') as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - 1024 * 1024))
            text = stream.read().decode('utf-8', errors='replace')
        endpoint = hub.path('debug', 'debug_hud_endpoint.json')
        if endpoint.exists() and endpoint.stat().st_mtime >= born:
            if json.loads(endpoint.read_bytes()).get('pid') != proc.pid:
                return Runtime()
        runs = hub.path('config', 'runs.json')
        rows = json.loads(runs.read_bytes()) if runs.exists() else []
        result = parse_runtime(text, rows, born, now.timestamp())
        if path.stat().st_size != size:
            return Runtime()
        return result
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        return Runtime()
