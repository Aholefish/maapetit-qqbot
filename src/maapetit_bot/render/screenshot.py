"""截图后处理：黑图检测、降采样、JPEG 压缩、临时文件清理（PRD §8.2）。"""

from __future__ import annotations

import io
import time
from pathlib import Path

from PIL import Image, ImageStat


def is_blank(image: Image.Image, tolerance: int = 3) -> tuple[bool, str]:
    """全黑/全白/纯色/尺寸为 0 判定。"""
    width, height = image.size
    if width < 8 or height < 8:
        return True, "尺寸异常"
    # 用 RGB 三通道统计：避免"红蓝对比强但灰度接近"的画面被误判为纯色
    small = image.convert("RGB").resize((32, 18))
    stat = ImageStat.Stat(small)
    means = stat.mean
    stds = stat.stddev
    spread = max(stds)
    if max(means) < 8 and spread < 6:
        return True, "全黑画面"
    if min(means) > 246 and spread < 6:
        return True, "全白画面"
    if spread < tolerance:
        return True, "纯色画面"
    return False, ""


def fingerprint(image: Image.Image) -> bytes:
    """用于判断与上一帧是否完全相同（游戏静帧除外，仅作辅助判据）。"""
    return image.convert("L").resize((32, 18)).tobytes()


def to_jpeg(
    image: Image.Image,
    max_width: int = 2560,
    quality: int = 94,
    max_bytes: int = 3 * 1024 * 1024,
) -> bytes:
    """尽量保留原始分辨率与细节：仅当超宽才缩放，质量从 94 起，按体积上限逐级下调。"""
    if image.width > max_width:
        ratio = max_width / image.width
        image = image.resize((max_width, max(1, int(image.height * ratio))), Image.LANCZOS)
    current_quality = quality
    data = b""
    for _ in range(8):
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=current_quality, subsampling=0, optimize=True)
        data = buffer.getvalue()
        if len(data) <= max_bytes:
            return data
        current_quality = max(70, current_quality - 4)
    return data


def to_png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def load_image(path: Path) -> Image.Image | None:
    try:
        with Image.open(path) as img:
            return img.convert("RGB")
    except Exception:
        return None


def cleanup_shots(directory: Path, max_age_hours: int = 24) -> int:
    """清理本次运行的临时截图（默认 24h）。"""
    removed = 0
    cutoff = time.time() - max_age_hours * 3600
    try:
        files = list(directory.glob("*.jpg")) + list(directory.glob("*.png"))
    except OSError:
        return 0
    for path in files:
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed
