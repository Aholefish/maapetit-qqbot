"""宿主状态的纯判定核心。

该模块只接收已经读取好的证据，不访问文件、进程或网络；所有消费者应优先使用
``HostStatus.phase``，避免各自重新组合宿主运行态。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..sources.runtime import Runtime

HostPhase = Literal[
    "offline", "idle", "preparing", "running", "paused", "stopping", "unknown"
]


@dataclass(frozen=True)
class HostEvidence:
    """一次快照所需的最小宿主证据。"""

    process_count: int
    runtime: Runtime
    conflicts: tuple[str, ...] = ()
    session_start: float = 0
    born: float = 0


@dataclass(frozen=True)
class HostStatus:
    """可解释、不可变的标准宿主状态。"""

    phase: HostPhase
    reason: str
    evidence: tuple[str, ...] = ()

    @property
    def actionable(self) -> bool:
        """只有空闲和运行允许进一步核对启停权限。"""
        return self.phase in {"idle", "running"}


def determine_host_status(evidence: HostEvidence) -> HostStatus:
    """按固定证据优先级判定宿主状态。

    进程数量优先于日志：不存在是 ``offline``，多个宿主是 ``unknown``。
    单宿主时只接受运行态解析器给出的明确 phase；任何冲突或未知都保守返回
    ``unknown``，不把未知降级成空闲。
    """

    if evidence.conflicts:
        return HostStatus("unknown", "证据冲突：" + "；".join(evidence.conflicts), ("conflict",))
    if evidence.process_count <= 0:
        return HostStatus("offline", "未检测到 MaaPetit 进程", ("process=none",))
    if evidence.process_count != 1:
        return HostStatus("unknown", "检测到多个 MaaPetit 进程，无法确认宿主代际", ("process=multiple",))

    runtime = evidence.runtime
    phase = runtime.phase
    if getattr(runtime, 'assist_only', False):
        return HostStatus('idle', '仅常驻辅助，自动任务空闲', ('process=single', 'assist-only'))
    if phase == 'idle' and evidence.session_start >= evidence.born and evidence.session_start > runtime.finish:
        return HostStatus('unknown', '新任务开始时间晚于宿主空闲记录', ('process=single', 'conflict=d1-newer'))
    if phase == "idle":
        return HostStatus("idle", "单宿主进程且运行态已确认空闲", ("process=single", "lifecycle=idle"))
    if phase == "preparing":
        return HostStatus("preparing", "宿主已进入任务准备阶段", ("process=single", "lifecycle=preparing"))
    if phase == "running":
        if getattr(runtime, 'paused', False):
            return HostStatus("paused", "宿主运行态明确处于暂停", ("process=single", "lifecycle=paused"))
        return HostStatus("running", "宿主已提交并处于运行中", ("process=single", "lifecycle=running"))
    if phase == "stopping":
        return HostStatus("stopping", "宿主出现停止迹象，结束结果尚未核实", ("process=single", "lifecycle=stopping"))
    return HostStatus("unknown", "宿主进程存在，但运行态证据不足或无效", ("process=single", "lifecycle=unknown"))


def phase_of(snapshot) -> HostPhase:
    """兼容旧测试夹具的读取入口；正式快照始终优先使用标准状态。"""

    status = getattr(snapshot, "host_status", None)
    if status is not None:
        return status.phase
    pids = getattr(snapshot, 'host_pids', ())
    if not getattr(snapshot, 'host_alive', bool(pids)):
        return 'offline'
    return determine_host_status(HostEvidence(len(pids), getattr(snapshot, 'runtime', Runtime()))).phase
