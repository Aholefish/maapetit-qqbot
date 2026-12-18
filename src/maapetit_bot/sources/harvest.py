"""Read only the active D3 account's cumulative harvest counters."""
import math
import time

LABELS = {'shore': '赶海', 'insect': '捕虫'}


class HarvestError(Exception):
    pass


def number(value):
    if type(value) in (int, float) and 0 <= value < 1e100 and math.isfinite(value):
        return value
    return None


def species(totals):
    items = totals.get('species')
    if not isinstance(items, dict):
        return []
    rows = [(name, entry['count']) for name, entry in items.items()
            if name.strip() and isinstance(entry, dict) and (number(entry.get('count')) or 0) > 0]
    return sorted(rows, key=lambda row: -row[1])


def read_totals(ledger, kind):
    for attempt in range(2):
        try:
            doc = ledger.harvest_doc()
            break
        except (OSError, ValueError, OverflowError) as exc:
            if not attempt:
                time.sleep(.15)
                continue
            if isinstance(exc, FileNotFoundError):
                raise HarvestError('当前账号暂无赶海/捕虫记录（宿主开启常驻收获统计后自动生成）') from exc
            reason = str(exc) if type(exc) is ValueError else '读取失败或文件损坏'
            raise HarvestError('收获账本暂不可用：' + reason) from exc
    if doc is None:
        raise HarvestError('尚未确定活动账号，无法读取收获统计')
    kinds = doc.get('kinds')
    if type(doc.get('schema_version')) is not int or not isinstance(kinds, dict):
        raise HarvestError('收获账本暂不可用：版本或分类无效')
    section = kinds.get(kind, {})
    totals = section.get('totals', {}) if isinstance(section, dict) else None
    if not isinstance(totals, dict):
        raise HarvestError('收获账本暂不可用：累计数据格式无效')
    if not number(totals.get('total_catches')) or not species(totals):
        raise HarvestError(f'暂无{LABELS[kind]}记录')
    return totals
