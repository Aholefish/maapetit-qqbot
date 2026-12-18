"""进程探测：判断 MaaPetit 宿主是否在运行（只读，不注入）。"""

from __future__ import annotations

from dataclasses import dataclass

try:
    import psutil
except Exception:  # pragma: no cover - psutil 是必需依赖，缺失时降级
    psutil = None  # type: ignore[assignment]


@dataclass
class HostProcess:
    pid: int
    name: str
    started_at: float | None = None


def host_processes() -> list[HostProcess]:
    """返回所有 MaaPetit 宿主进程。

    名称按「以 maapetit 开头」匹配而不是严格等于 `MaaPetit.exe`：宿主升级后
    可能改名（MaaPetit_2.exe 等），严格匹配会让「托盘随宿主显隐」失效。
    本插件自己的 exe（MaaPetitBot*）与安装包（MaaPetitQQBot-Setup*）必须排除，
    否则会把安装程序当宿主。
    """
    if psutil is None:
        return []
    own_prefixes = ("maapetitbot", "maapetitqqbot")
    found: list[HostProcess] = []
    for proc in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            name = proc.info.get("name") or ""
            lowered = name.lower()
            if lowered.startswith("maapetit") and not lowered.startswith(own_prefixes):
                found.append(
                    HostProcess(
                        pid=int(proc.info["pid"]),
                        name=name,
                        started_at=proc.info.get("create_time"),
                    )
                )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return found


def host_running() -> bool:
    return bool(host_processes())


def game_processes(keywords: tuple[str, ...] = ("petitplanet", "星布谷地")) -> list[str]:
    if psutil is None:
        return []
    names: list[str] = []
    for proc in psutil.process_iter(["name"]):
        try:
            name = (proc.info.get("name") or "").lower()
        except Exception:
            continue
        if any(k.lower() in name for k in keywords):
            names.append(name)
    return names
