"""截图：黑图检测、高质量截图与焕彩附件适配、临时文件清理。"""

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
    small = image.resize((32, 18), Image.Resampling.BOX).convert('RGB')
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


# 即使按 Base64 后的请求体计算也小于 5M，预留 JSON 开销。
DIRECT_LIMIT = 3_740_000


def to_jpeg(image: Image.Image, *, slow=False) -> bytes:
    """正常路径只编码一次，不做循环试压；慢链路保持清晰度，适当减小尺寸。"""
    if image.mode != 'RGB':
        image = image.convert('RGB')
    for edge, quality in ((1600 if slow else max(image.size), 86 if slow else 88), (1920, 85)):
        if max(image.size) > edge:
            image = image.copy()
            image.thumbnail((edge, edge), Image.Resampling.BILINEAR)
        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', quality=quality, optimize=False)
        if buffer.tell() <= DIRECT_LIMIT:
            return buffer.getvalue()
    raise ValueError('图片超出 QQ 直传限制')


def for_upload(data: bytes, *, radiant=False) -> bytes:
    # 焕彩 PNG 虽未超出直传限制，但在实际链路上经常超过上传超时。
    if len(data) <= DIRECT_LIMIT and not (radiant and len(data) > 512 * 1024):
        return data
    with Image.open(io.BytesIO(data), formats=['JPEG', 'PNG']) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError('图片像素过大')
        encoded = to_jpeg(image, slow=radiant)
        return encoded if len(encoded) < len(data) else data


def load_image(data: bytes) -> Image.Image | None:
    try:
        with Image.open(io.BytesIO(data), formats=['PNG', 'JPEG']) as img:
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
