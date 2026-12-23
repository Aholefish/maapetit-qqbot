"""通知意图与发送门禁。所有占位操作均在同一个事件循环内同步完成。"""
from collections import deque
from dataclasses import dataclass
from datetime import datetime

from .. import util


@dataclass(frozen=True)
class Notification:
    kind: str
    session: str
    key: str
    text: str
    attachments: tuple[bytes, ...] = ()
    critical: bool = False


@dataclass(frozen=True)
class DeliveryResult:
    api_accepted: bool
    text_accepted: bool = False
    device_received: bool | None = None

    def __bool__(self):
        return self.api_accepted


def quiet(cfg, now: datetime) -> bool:
    a = cfg.alerts
    return a.quiet_enabled is True and util.in_range(
        now, util.parse_hhmm(a.quiet_start, now.time()), util.parse_hhmm(a.quiet_end, now.time()))


class NotificationPolicy:
    switches = {
        'stopped': 'task_stopped', 'run_failed': 'task_stopped', 'host_exit': 'host_exit',
        'silent': 'silent_task', 'completion': 'notify_completion', 'daily': 'daily_report',
        'status_start': 'periodic_on_start', 'status_periodic': 'periodic_enabled', 'no_catch': 'no_catch',
    }

    def __init__(self):
        self.sent: dict[str, float] = {}
        self.pending: set[str] = set()
        self.periods: deque[str] = deque(maxlen=128)
        self.status_sessions: deque[str] = deque(maxlen=50)

    def blocked(self, kind, cfg, enabled, critical, quiet_now):
        if kind == 'test':
            return ''
        if not enabled or (not critical and quiet_now):
            return '静默抑制'
        switch = self.switches.get(kind)
        return '通知已关闭' if switch and not getattr(cfg.alerts, switch) else ''

    def reserve(self, notice, cutoff):
        for key in [k for k, stamp in self.sent.items() if stamp <= cutoff]:
            del self.sent[key]
        key = notice.key
        if key in self.pending or key in self.sent:
            return False
        if notice.kind in ('status_start', 'status_periodic') and notice.session in self.status_sessions:
            return False
        if notice.kind == 'status_periodic':
            if key in self.periods:
                return False
            self.periods.append(key)
        self.pending.add(key)
        return True

    def finish(self, notice, accepted, stamp):
        self.pending.discard(notice.key)
        if accepted:
            self.sent[notice.key] = stamp
            if notice.kind in ('status_start', 'status_periodic') and notice.session:
                self.status_sessions.append(notice.session)
