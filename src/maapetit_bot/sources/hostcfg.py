"""D4/D5 数据源：MXU 配置与中文任务标签。

- D4 ``config/mxu-MaaPetit.json``：用户启用了哪些任务、任务选项；
- D5 ``resource/i18n/zh_cn.json``：``task.<taskName>.label`` 中文名。

任务状态（运行中/失败等）不来自这里，而由 D1 事件流补充，见 ``core.snapshot``。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .base import SourceHub


@dataclass
class OptionSummary:
    key: str
    label: str
    value: str


@dataclass
class TaskEntry:
    task_name: str
    label: str
    enabled: bool
    instance_name: str
    instance_id: str
    options: list[OptionSummary] = field(default_factory=list)
    no_catch_notify: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "task": self.task_name,
            "label": self.label,
            "enabled": self.enabled,
            "instance": self.instance_name,
            "options": [{"label": o.label, "value": o.value} for o in self.options],
        }


@dataclass
class HostConfigData:
    instances: list[dict[str, object]] = field(default_factory=list)
    tasks: list[TaskEntry] = field(default_factory=list)
    window_name: str = ""
    game_exe: str = ""
    labels: dict[str, str] = field(default_factory=dict)

    def no_catch_notify_enabled(self, task_name: str) -> bool:
        # 事件没有实例编号，同名任务中任一启用且勾选的条目生效。
        return any(t.task_name == task_name and t.enabled and t.no_catch_notify for t in self.tasks)

    def enabled_tasks(self) -> list[TaskEntry]:
        return [t for t in self.tasks if t.enabled]

    def task_label(self, task_name: str) -> str:
        return self.labels.get(task_name, task_name)


# 常见选项的中文呈现（不做任何修改，仅展示）
_OPTION_LABELS = {
    "CoastalFishing_MaxCatches": "上钩上限",
    "CoastalFishing_CustomStop": "自定义停止",
    "CoastalFishing_TargetQuality": "目标品质",
    "CoastalFishing_AutoEat": "自动进食",
    "CoastalFishing_RecordHarvest": "记录渔获",
    "CoastalFishing_AutoClaimFootprints": "顺手领足迹",
    "CoastalFishing_CustomStopLimits": "停止条件",
    "AutoCook_MaxQuality": "目标品质",
}
_CASE_LABELS = {
    "unlimited": "不限",
    "all": "全部鱼影",
    "gold": "金",
    "purple": "紫及以下",
    "blue": "蓝及以下",
}


class HostConfigSource:
    def __init__(self, hub: SourceHub) -> None:
        self.hub = hub
        self._cache: tuple[float, HostConfigData | None, str] | None = None

    @property
    def config_path(self) -> Path:
        return self.hub.path("config", "mxu-MaaPetit.json")

    @property
    def i18n_path(self) -> Path:
        return self.hub.path("resource", "i18n", "zh_cn.json")

    def load(self) -> HostConfigData | None:
        try:
            mtime = self.config_path.stat().st_mtime
        except OSError:
            self.hub.set_health("config", "MXU 配置 (D4)", False, "未找到 mxu-MaaPetit.json", str(self.config_path))
            return None
        if self._cache and self._cache[0] == mtime:
            if self._cache[1] is None:
                self.hub.set_health("config", "MXU 配置 (D4)", False, self._cache[2], str(self.config_path))
            return self._cache[1]
        data, detail = self._parse()
        self._cache = (mtime, data, detail)
        self.hub.set_health("config", "MXU 配置 (D4)", data is not None, detail, str(self.config_path))
        return data

    def _parse(self) -> tuple[HostConfigData | None, str]:
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            return None, f"解析失败：{exc}"
        if not isinstance(raw, dict) or not isinstance(raw.get("instances"), list):
            return None, "缺少 instances 字段（格式可能已变）"
        labels = self._load_labels()
        data = HostConfigData(labels=labels)
        for inst in raw["instances"]:
            if not isinstance(inst, dict):
                continue
            inst_name = str(inst.get("name") or inst.get("id") or "未命名实例")
            device = inst.get("savedDevice") or {}
            if isinstance(device, dict):
                data.window_name = data.window_name or str(device.get("windowName") or "")
                data.game_exe = data.game_exe or str(device.get("connectedProgramPath") or "")
            tasks = inst.get("tasks") or []
            data.instances.append(
                {
                    "id": str(inst.get("id") or ""),
                    "name": inst_name,
                    "task_count": len(tasks),
                }
            )
            for task in tasks:
                if not isinstance(task, dict):
                    continue
                name = str(task.get("taskName") or "")
                if not name:
                    continue
                options = task.get('optionValues') or {}
                notice = options.get('SharedFishing_NoCatchNotify') if isinstance(options, dict) else None
                data.tasks.append(
                    TaskEntry(
                        task_name=name,
                        label=labels.get(name, name),
                        enabled=bool(task.get("enabled", False)),
                        no_catch_notify=(task.get('enabled') is True and isinstance(notice, dict)
                                         and notice.get('type') == 'switch' and notice.get('value') is True),
                        instance_name=inst_name,
                        instance_id=str(inst.get("id") or ""),
                        options=self._options(task.get("optionValues") or {}),
                    )
                )
        enabled = len(data.enabled_tasks())
        return data, f"{len(data.instances)} 个实例 / {enabled} 个启用任务"

    def _options(self, raw: dict[str, object]) -> list[OptionSummary]:
        out: list[OptionSummary] = []
        for key, item in raw.items():
            if not isinstance(item, dict):
                continue
            label = _OPTION_LABELS.get(key, key)
            if key == "CoastalFishing_CustomStopLimits":
                values = item.get("values") or {}
                if isinstance(values, dict):
                    minutes = str(values.get("max_duration_minutes") or "").strip()
                    if minutes:
                        out.append(OptionSummary(key, "最长运行", f"{minutes} 分钟"))
                continue
            if "caseName" in item:
                case = str(item.get("caseName") or "")
                out.append(OptionSummary(key, label, _CASE_LABELS.get(case, case)))
            elif "value" in item:
                value = item.get("value")
                out.append(OptionSummary(key, label, "开" if value is True else "关" if value is False else str(value)))
        return out

    def _load_labels(self) -> dict[str, str]:
        try:
            raw = json.loads(self.i18n_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            self.hub.set_health("i18n", "中文标签 (D5)", False, "未找到 zh_cn.json", str(self.i18n_path))
            return {}
        labels = {}
        for key, value in raw.items():
            if not isinstance(value, str):
                continue
            if key.startswith("task.") and key.endswith(".label"):
                name = key[len("task.") : -len(".label")]
                if name and "." not in name:
                    labels[name] = value
        self.hub.set_health("i18n", "中文标签 (D5)", bool(labels), f"{len(labels)} 个任务标签", str(self.i18n_path))
        return labels
