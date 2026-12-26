"""单条本地停止预约。只在事件循环内更新，先落盘再改变内存状态。"""
from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from .. import settings, util


def command(text):
    raw = text.strip().replace('／', '/').removeprefix('/')
    if raw in ('定时', '取消定时'):
        return raw
    match = re.fullmatch(r'(?:定时停止|停止)[ \t]*(.+)', raw)
    if match:
        return match[1].strip() if match[1].strip() not in ('定时', '取消定时') else ''
    match = re.fullmatch(r'([0-9半].*?)后停止', raw)
    if match:
        return match[1]
    match = re.fullmatch(r'凌晨([0-9]|0[0-9])点停止', raw)
    if match:
        return match[1] + ':00'
    return None


def deadline(arg, now):
    clock = re.fullmatch(r'([01]?[0-9]|2[0-3])[:：]([0-5][0-9])', arg)
    if clock:
        due = now.replace(hour=int(clock[1]), minute=int(clock[2]), second=0, microsecond=0)
        return due if due > now else due + timedelta(days=1)
    if arg == '半小时':
        return now + timedelta(minutes=30)
    duration = re.fullmatch(r'(?:([0-9]+)(?:小时|h))?(?:([0-9]+)(?:分钟|m))?', arg)
    if duration:
        minutes = int(duration[1] or 0) * 60 + int(duration[2] or 0)
        if minutes:
            return now + timedelta(minutes=minutes)
    raise ValueError('无效时间')


def identity(target):
    # 与 Snapshot.identity 一致，不依赖重启后可能由账本重建的显示字段。
    return [target[0], target[7], target[5], list(target[6]), target[3]]


@dataclass(frozen=True)
class Plan:
    owner: str
    due: float
    target: list
    action: str

    def summary(self):
        now = util.now_local()
        hours, minutes = divmod(max(0, math.ceil((self.due - now.timestamp()) / 60)), 60)
        when = datetime.fromtimestamp(self.due, now.tzinfo)
        return f'定时停止：{when:%Y-%m-%d %H:%M:%S}（剩余{hours}小时{minutes}分钟）'


class Schedule:
    pending: Plan | None = None

    @property
    def path(self):
        return settings.data_dir() / 'scheduled_stop.json'

    def save(self, plan=None):
        payload = {'status': 'consumed'} if plan is None else {'status': 'pending', **asdict(plan)}
        settings._atomic_write_json(self.path, payload)
        self.pending = plan

    def restore(self):
        self.pending = None
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or data.pop('status', None) != 'pending':
                return
            plan = Plan(**data)
            if (not isinstance(plan.owner, str) or not plan.owner or not isinstance(plan.action, str)
                    or not isinstance(plan.target, list) or len(plan.target) != 5
                    or not math.isfinite(plan.due)):
                raise ValueError('预约数据无效')
            if plan.due <= util.now_local().timestamp():
                self.save()
                logging.getLogger('bot').info('启动时定时停止已过期，不补发。')
                return
            plan.summary()  # 验证本地可表示的日期范围
            self.pending = plan
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, OverflowError):
            logging.getLogger('bot').warning('预约读取失败，未恢复定时停止。', exc_info=True)
