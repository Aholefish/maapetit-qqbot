"""数据源适配器：把 MaaPetit 的文件约定翻译成插件内部模型。

设计原则（PRD §5、§8.1 R-06）：
- 只读宿主文件，绝不写入宿主目录；
- 任一数据源缺失/格式漂移时返回"不可用"而不是抛异常；
- 每个适配器暴露 ``health()`` 供控制台诊断页与 ``/状态`` 顶部降级提示使用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class SourceHealth:
    """单个数据源的健康状态。"""

    key: str
    label: str
    ok: bool
    detail: str = ""
    path: str = ""
    checked_at: datetime = field(default_factory=datetime.now)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "ok": self.ok,
            "detail": self.detail,
            "path": self.path,
            "checked_at": self.checked_at.strftime("%Y-%m-%d %H:%M:%S"),
        }


class SourceHub:
    """宿主路径 + 数据源健康汇总。"""

    def __init__(self, host_path: str) -> None:
        self.host_path = host_path
        self._health: dict[str, SourceHealth] = {}

    # -- 路径
    @property
    def root(self) -> Path:
        return Path(self.host_path)

    def path(self, *parts: str) -> Path:
        return self.root.joinpath(*parts)

    # -- 健康登记
    def set_health(self, key: str, label: str, ok: bool, detail: str = "", path: str = "") -> SourceHealth:
        item = SourceHealth(key=key, label=label, ok=ok, detail=detail, path=path)
        self._health[key] = item
        return item

    def health(self) -> list[SourceHealth]:
        return list(self._health.values())

    def unhealthy(self) -> list[SourceHealth]:
        return [h for h in self._health.values() if not h.ok]

    def healthy(self) -> bool:
        return not self.unhealthy()

    def health_warning_line(self) -> str:
        """``/状态`` 顶部的降级提示；全部正常返回空串。"""
        bad = self.unhealthy()
        if not bad:
            return ""
        names = "、".join(f"{h.label}" for h in bad[:4])
        more = "等" if len(bad) > 4 else ""
        return f"⚠️ 数据源异常：{names}{more}（控制台「诊断」可查看）"
