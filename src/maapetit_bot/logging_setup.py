"""插件自身日志：滚动文件 + 可选控制台，敏感字段脱敏。"""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
from pathlib import Path
from typing import Iterable

from . import settings

_SECRETS: set[str] = set()
_PATTERNS = [
    re.compile(r'("(?:secret|token|appsecret|secret_enc)"\s*:\s*")([^"]+)(")', re.I),
    re.compile(r"(AppSecret\s*[=:]\s*)(\S+)", re.I),
    re.compile(r"(access_token\s*[=:]\s*)(\S+)", re.I),
]


def register_secret(value: str) -> None:
    if value and len(value) >= 6:
        _SECRETS.add(value)


def mask_text(text: str) -> str:
    if not text:
        return text
    out = text
    for secret in _SECRETS:
        out = out.replace(secret, "••••••")
    for pattern in _PATTERNS:
        out = pattern.sub(lambda m: m.group(1) + "••••••" + (m.group(3) if m.lastindex and m.lastindex >= 3 else ""), out)
    return out


class _MaskFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            masked = mask_text(message)
            if masked != message:
                record.msg = masked
                record.args = ()
        except Exception:
            pass
        return True


def setup_logging(
    name: str = "bot",
    level: int = logging.INFO,
    console: bool = False,
    extra_secrets: Iterable[str] = (),
    log_dir: Path | None = None,
    log_prefix: str | None = None,
) -> logging.Logger:
    for s in extra_secrets:
        register_secret(s)
    logger = logging.getLogger(name)
    if getattr(logger, "_maapetit_configured", False):
        return logger
    logger.setLevel(level)
    logger.propagate = False
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-5s [%(name)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    target_dir = log_dir or settings.logs_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    prefix = log_prefix or name
    path = target_dir / f"{prefix}-{__import__('datetime').date.today():%Y%m%d}.log"
    try:
        fh = logging.handlers.RotatingFileHandler(
            path, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        fh.addFilter(_MaskFilter())
        logger.addHandler(fh)
    except OSError:
        pass
    if console:
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(fmt)
        ch.addFilter(_MaskFilter())
        logger.addHandler(ch)
    logger._maapetit_configured = True  # type: ignore[attr-defined]
    return logger
