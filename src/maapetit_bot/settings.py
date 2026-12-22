"""路径、配置与 Windows DPAPI 加密。

配置布局见 PRD 附录 B：
    %LOCALAPPDATA%\\MaaPetitQQBot\\data\\config.json
开发/测试可用环境变量 ``MAAPETIT_BOT_HOME`` 指向任意目录。
"""

from __future__ import annotations

import base64
import copy
import ctypes
import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_NAME = "MaaPetitQQBot"
PROTECT_PREFIX = "dpapi:"

# ---------------------------------------------------------------- 路径


def app_home() -> Path:
    override = os.environ.get("MAAPETIT_BOT_HOME")
    if override:
        base = Path(override).expanduser()
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME
    else:
        base = Path.home() / ".maapetit-qqbot"
    return base.resolve()


def data_dir() -> Path:
    return _ensure(app_home() / "data")


def cache_dir() -> Path:
    return _ensure(app_home() / "cache")


def shots_dir() -> Path:
    return _ensure(cache_dir() / "shots")


def logs_dir() -> Path:
    return _ensure(data_dir() / "logs")


def port_file() -> Path:
    return app_home() / "port.txt"


def _ensure(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------- DPAPI


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi(data: bytes, protect: bool) -> bytes | None:
    """调用 CryptProtectData / CryptUnprotectData（当前用户作用域，无 UI）。"""
    if sys.platform != "win32":
        return None
    try:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    except OSError:
        return None

    buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        0x1,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(blob_out),
    )
    if not ok:
        return None
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def encrypt_secret(plain: str) -> str:
    """加密敏感字段；返回带 ``dpapi:`` 前缀的 base64。无 DPAPI 时退化为明文并标记。"""
    if not plain:
        return ""
    if plain.startswith(PROTECT_PREFIX) or plain.startswith("plain:"):
        return plain
    raw = plain.encode("utf-8")
    sealed = _dpapi(raw, protect=True)
    if sealed is None:
        return "plain:" + plain
    return PROTECT_PREFIX + base64.b64encode(sealed).decode("ascii")


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    if value.startswith("plain:"):
        return value[len("plain:") :]
    if not value.startswith(PROTECT_PREFIX):
        return value
    try:
        sealed = base64.b64decode(value[len(PROTECT_PREFIX) :])
    except Exception:
        return ""
    raw = _dpapi(sealed, protect=False)
    return raw.decode("utf-8", "replace") if raw is not None else ""


def mask_secret(value: str, keep: int = 4) -> str:
    if not value:
        return ""
    tail = value[-keep:] if len(value) > keep else ""
    return "••••••" + tail


# ---------------------------------------------------------------- 配置模型


@dataclass
class QqConfig:
    appid: str = ""
    secret_enc: str = ""
    token: str = ""
    enabled: bool = True
    sandbox: bool = False
    # C2C 场景下 QQ 只下发 user_openid，白名单同时支持 QQ 号与 openid
    allow_openid_auto: bool = False
    # 一次性配对：白名单里还没有任何 openid 时，自动授权第一条私聊的 openid
    auto_pair: bool = False

    @property
    def secret(self) -> str:
        return decrypt_secret(self.secret_enc)

    @property
    def configured(self) -> bool:
        return bool(self.appid and self.secret)

    def set_secret(self, plain: str) -> None:
        self.secret_enc = encrypt_secret(plain)


@dataclass
class AlertConfig:
    task_stopped: bool = True
    failure_streak: bool = True
    host_exit: bool = True
    silent_task: bool = False
    daily_report: bool = True
    notify_completion: bool = False
    dedupe_minutes: int = 10
    no_catch: bool = False
    radiant_use_host_screenshot: bool = True
    radiant_screenshot_wait_ms: int = 3000
    radiant_screenshot_dir: str = ''
    quiet_enabled: bool = False
    quiet_start: str = "01:00"
    quiet_end: str = "05:40"
    silent_minutes: int = 30
    streak_threshold: int = 3
    # 定时状态推送
    status_screenshot: bool = True
    periodic_enabled: bool = False      # 是否按间隔定时推送状态
    periodic_minutes: int = 30          # 间隔分钟
    periodic_on_start: bool = True      # 任务开始时立即推一条

    def quiet_hours(self) -> tuple[str, str]:
        return (self.quiet_start, self.quiet_end)


@dataclass
class UiConfig:
    report_time: str = "06:00"
    screenshot_enabled: bool = True
    screenshot_min_interval_sec: int = 8
    screenshot_cache_sec: int = 15
    log_retention_days: int = 14
    tray_enabled: bool = True
    tray_follow_host: bool = False      # True=随 MaaPetit 显隐；False=始终常驻
    autostart: bool = True
    theme: str = "light"
    remote_start_enabled: bool = False
    remote_start_hotkey: str = "Ctrl+Alt+F10"
    stop_hotkey_enabled: bool = True
    remote_stop_enabled: bool = False
    remote_stop_hotkey: str = 'F11'
    update_channel: str = 'auto'


@dataclass
class Config:
    version: int = 1
    host_path: str = ""
    qq: QqConfig = field(default_factory=QqConfig)
    alerts: AlertConfig = field(default_factory=AlertConfig)
    ui: UiConfig = field(default_factory=UiConfig)
    whitelist: list[str] = field(default_factory=list)
    setup_done: bool = False
    session_token: str = ""
    daily_report_sent_on: str = ""

    # ---- 反序列化/序列化
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Config":
        data = data or {}
        cfg = cls()
        cfg.version = int(data.get("version", 1))
        cfg.host_path = str(data.get("host_path") or "")
        cfg.whitelist = [str(x) for x in (data.get("whitelist") or [])]
        cfg.setup_done = bool(data.get("setup_done", False))
        cfg.session_token = str(data.get("session_token") or "")
        cfg.daily_report_sent_on = str(data.get("daily_report_sent_on") or "")
        for key, klass in (("qq", QqConfig), ("alerts", AlertConfig), ("ui", UiConfig)):
            raw = data.get(key) or {}
            obj = klass()
            for f_name in klass.__dataclass_fields__:
                if f_name in raw:
                    setattr(obj, f_name, raw[f_name])
            setattr(cfg, key, obj)
        return cfg

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "host_path": self.host_path,
            "daily_report_sent_on": self.daily_report_sent_on,
            "qq": {
                "appid": self.qq.appid,
                "secret_enc": self.qq.secret_enc,
                "token": self.qq.token,
                "enabled": self.qq.enabled,
                "sandbox": self.qq.sandbox,
                "allow_openid_auto": self.qq.allow_openid_auto,
                "auto_pair": self.qq.auto_pair,
            },
            "alerts": {
                "task_stopped": self.alerts.task_stopped,
                "failure_streak": self.alerts.failure_streak,
                "host_exit": self.alerts.host_exit,
                "silent_task": self.alerts.silent_task,
                "daily_report": self.alerts.daily_report,
                "notify_completion": self.alerts.notify_completion,
                'no_catch': self.alerts.no_catch,
                "dedupe_minutes": self.alerts.dedupe_minutes,
                'radiant_use_host_screenshot': self.alerts.radiant_use_host_screenshot,
                'radiant_screenshot_wait_ms': self.alerts.radiant_screenshot_wait_ms,
                'radiant_screenshot_dir': self.alerts.radiant_screenshot_dir,
                "quiet_enabled": self.alerts.quiet_enabled,
                "quiet_start": self.alerts.quiet_start,
                "quiet_end": self.alerts.quiet_end,
                "silent_minutes": self.alerts.silent_minutes,
                "streak_threshold": self.alerts.streak_threshold,
                "periodic_enabled": self.alerts.periodic_enabled,
                "periodic_minutes": self.alerts.periodic_minutes,
                "periodic_on_start": self.alerts.periodic_on_start,
                "status_screenshot": self.alerts.status_screenshot,
            },
            "ui": {
                "report_time": self.ui.report_time,
                "screenshot_enabled": self.ui.screenshot_enabled,
                "screenshot_min_interval_sec": self.ui.screenshot_min_interval_sec,
                "screenshot_cache_sec": self.ui.screenshot_cache_sec,
                "log_retention_days": self.ui.log_retention_days,
                "tray_enabled": self.ui.tray_enabled,
                "tray_follow_host": self.ui.tray_follow_host,
                "autostart": self.ui.autostart,
                "theme": self.ui.theme,
                "update_channel": self.ui.update_channel,
                'stop_hotkey_enabled': self.ui.stop_hotkey_enabled,
                'remote_stop_enabled': self.ui.remote_stop_enabled,
                'remote_stop_hotkey': self.ui.remote_stop_hotkey,
                "remote_start_enabled": self.ui.remote_start_enabled,
                "remote_start_hotkey": self.ui.remote_start_hotkey,
            },
            "whitelist": list(self.whitelist),
            "setup_done": self.setup_done,
            "session_token": self.session_token,
        }

    # ---- 白名单
    def is_allowed(self, qq: str | None = None, openid: str | None = None) -> bool:
        if not self.whitelist:
            return False
        normalized = {_norm_identity(x) for x in self.whitelist}
        if openid and _norm_identity("openid:" + openid) in normalized:
            return True
        if qq and _norm_identity(qq) in normalized:
            return True
        return False

    def add_whitelist(self, entry: str) -> bool:
        entry = entry.strip()
        if not entry:
            return False
        if _norm_identity(entry) in {_norm_identity(x) for x in self.whitelist}:
            return False
        self.whitelist.append(entry)
        return True

    def remove_whitelist(self, entry: str) -> bool:
        target = _norm_identity(entry)
        before = len(self.whitelist)
        self.whitelist = [x for x in self.whitelist if _norm_identity(x) != target]
        return len(self.whitelist) != before


def _norm_identity(value: str) -> str:
    value = value.strip()
    if value.lower().startswith("openid:"):
        return "openid:" + value[7:].strip()
    return value


# ---------------------------------------------------------------- 读写


class ConfigStore:
    """config.json + whitelist.json 的原子读写。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (data_dir() / "config.json")
        self.whitelist_path = self.path.parent / "whitelist.json"
        self._lock = __import__("threading").RLock()
        self.config = Config()

    def load(self) -> Config:
        with self._lock:
            raw: dict[str, Any] = {}
            if self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                except Exception:
                    raw = {}
            cfg = Config.from_dict(raw)
            # 白名单单独存一份，便于手工编辑与迁移
            if self.whitelist_path.exists():
                try:
                    wl = json.loads(self.whitelist_path.read_text(encoding="utf-8-sig"))
                    if isinstance(wl, list):
                        cfg.whitelist = [str(x) for x in wl]
                    elif isinstance(wl, dict) and isinstance(wl.get("whitelist"), list):
                        cfg.whitelist = [str(x) for x in wl["whitelist"]]
                except Exception:
                    pass
            cfg.host_path = normalize_host_path(cfg.host_path)
            if not cfg.host_path:
                cfg.host_path = detect_host_path() or ""
            self.config = cfg
            return cfg

    def save(self, cfg: Config | None = None) -> None:
        with self._lock:
            cfg = cfg or self.config
            self.config = cfg
            _atomic_write_json(self.path, cfg.to_dict())
            _atomic_write_json(self.whitelist_path, list(cfg.whitelist))

    def snapshot(self) -> Config:
        with self._lock:
            return Config.from_dict(copy.deepcopy(self.config.to_dict()))

    def update(self, **dotted: Any) -> Config:
        """按 ``qq.appid`` 形式更新字段并落盘。

        写前先从磁盘重新读取，避免用进程启动时的旧快照覆盖别处刚保存的配置
        （例如守护退出时把向导刚写入的凭据清空）。
        """
        with self._lock:
            self.load()
            cfg = self.config
            for key, value in dotted.items():
                obj: Any = cfg
                parts = key.split(".")
                for part in parts[:-1]:
                    obj = getattr(obj, part)
                if not hasattr(obj, parts[-1]):
                    raise KeyError(key)
                setattr(obj, parts[-1], value)
            self.save(cfg)
            return cfg


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


# ---------------------------------------------------------------- 宿主探测

# 宿主版本会变动目录结构（新版本已移除 agent/），只校验稳定标志
_HOST_MARKERS = ("MaaPetit.exe", "interface.json")


def detect_host_path() -> str | None:
    """自动探测 MaaPetit 安装目录：注册表/常见路径/占位处。"""
    candidates: list[Path] = []
    env = os.environ.get("MAAPETIT_HOME")
    if env:
        candidates.append(Path(env))
    for drive in ("C:", "D:", "E:", "F:"):
        for rel in ("MaaPetit", "Program Files/MaaPetit", "Games/MaaPetit", "buff/maapetit"):
            candidates.append(Path(f"{drive}/{rel}"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates += [Path(local) / "MaaPetit", Path(local) / "Programs" / "MaaPetit"]
    for cand in candidates:
        try:
            if cand.is_dir() and (cand / "MaaPetit.exe").exists():
                return str(cand)
        except OSError:
            continue
    return None


def normalize_host_path(value: str) -> str:
    """规范化用户填写的宿主路径：去引号、统一分隔符、折叠重复斜杠。"""
    text = (value or "").strip().strip('"').strip("'")
    if not text:
        return ""
    text = text.replace("/", os.sep).replace(os.sep * 2, os.sep)
    try:
        return str(Path(text))
    except (OSError, ValueError):
        return text


def validate_host_path(path: str) -> tuple[bool, str]:
    p = Path(path)
    if not path:
        return False, "未填写 MaaPetit 安装路径"
    if not p.is_dir():
        return False, f"目录不存在：{p}"
    missing = [m for m in _HOST_MARKERS if not (p / m).exists()]
    if missing:
        return False, "目录结构不像 MaaPetit，缺少：" + "、".join(missing)
    return True, "路径有效"
