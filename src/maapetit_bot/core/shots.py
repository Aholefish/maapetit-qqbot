"""截图服务：限频、单飞、错峰、黑图检测、D6 兜底（PRD §8.2 方案 B）。"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import settings, util
from ..render import screenshot as post
from ..sources import EventStream, HostConfigSource, ShotsSource, SourceHub
from ..win32 import capture as win_capture


@dataclass
class ShotResult:
    ok: bool
    jpeg: bytes | None = None
    caption: str = ""
    reason: str = ""
    source: str = "none"  # screen | onerror | none
    elapsed_ms: float = 0.0
    captured_at: str = ""

    @property
    def image(self) -> bytes | None:
        return self.jpeg


class ShotService:
    def __init__(
        self,
        hub: SourceHub,
        events: EventStream,
        shots: ShotsSource,
        config_provider: Callable[[], settings.Config],
    ) -> None:
        self.hub = hub
        self.events = events
        self.shots = shots
        self.config = config_provider
        self._lock = asyncio.Lock()
        self._cache: ShotResult | None = None
        self._cache_at = 0.0
        self._last_attempt = 0.0
        self._failures = 0
        self._last_fingerprint: bytes | None = None
        self.last_result: ShotResult | None = None
        self.total = 0
        self.failed = 0

    async def capture(self, force: bool = False, *, fresh: bool = False) -> ShotResult:
        cfg = self.config()
        if not cfg.ui.screenshot_enabled and not force:
            return self._done(
                ShotResult(False, reason="截图功能已在控制台关闭", source="none"), cache=False
            )
        now = time.monotonic()
        async with self._lock:
            now = time.monotonic()
            if (
                self._cache
                and self._cache.jpeg
                and now - self._cache_at < cfg.ui.screenshot_cache_sec
                and not force and not fresh
            ):
                return self._cache

            interval = max(1, cfg.ui.screenshot_min_interval_sec)
            wait = interval - (now - self._last_attempt)
            if wait > 0:
                await asyncio.sleep(min(wait, interval))

            self._last_attempt = time.monotonic()
            # 全屏抓取：GDI BitBlt 屏幕 DC，不依赖游戏窗口、不含 FramePool
            result = await asyncio.to_thread(win_capture.capture_screen)
            self.total += 1
            if not result.ok or result.image is None:
                return self._fallback(result.reason or "抓帧失败")

            blank, why = post.is_blank(result.image)
            if blank:
                return self._fallback(why)

            # 与上一帧完全相同仅作记录：游戏静帧是正常现象，不据此判失败
            self._last_fingerprint = post.fingerprint(result.image)
            jpeg = post.to_jpeg(result.image)
            caption = f"📷 全屏画面 · {util.now_local():%H:%M:%S}（{result.image.width}×{result.image.height}）"
            shot = ShotResult(True, jpeg=jpeg, caption=caption, source="screen", elapsed_ms=result.elapsed_ms,
                              captured_at=util.now_local().strftime("%Y-%m-%d %H:%M:%S"))
            self._failures = 0
            self._save(shot)
            self._cache = shot
            self._cache_at = time.monotonic()
            return self._done(shot)

    async def latest_or_failure(self) -> ShotResult:
        """网页"看现场"：优先复用最近一次成功帧，否则给 D6。"""
        if self._cache and self._cache.jpeg:
            return self._cache
        return self._fallback("尚未抓取过画面", allow_fallback=True)

    # -- 内部
    def _offset_delay(self) -> float:
        """错峰：宿主刚有识别事件时延后 0.5–1.5s 再抓。"""
        last = self.events.last_event_at()
        if not last:
            return 0.0
        delta = (util.now_local() - last).total_seconds()
        if 0 <= delta < 0.5:
            return random.uniform(0.5, 1.5)
        return 0.0

    def _fallback(self, reason: str, allow_fallback: bool = True) -> ShotResult:
        self._failures += 1
        self.failed += 1
        if allow_fallback:
            shot = self._from_on_error()
            if shot:
                shot.reason = reason
                self._done(shot, cache=False)
                return shot
            if self.shots.latest() is not None:
                reason = f"{reason}；最近失败截图也是黑屏"
        return self._done(
            ShotResult(
                False,
                reason=reason,
                caption=(
                    "当前取不到全屏画面（可能处于锁屏/远程桌面最小化）。\n"
                    f"原因：{reason}\n"
                    "可到控制台查看最近失败截图。"
                ),
                source="none",
            ),
            cache=False,
        )

    def _from_on_error(self) -> ShotResult | None:
        latest = self.shots.latest()
        if latest is None:
            return None
        image = post.load_image(latest.image_path)
        if image is None:
            return None
        blank, _ = post.is_blank(image)
        if blank:
            return None
        jpeg = post.to_jpeg(image)
        caption = f"📷 任务失败现场（{latest.at:%m-%d %H:%M}）"
        if latest.reason:
            caption += f" · {latest.reason}"
        if latest.node:
            caption += f"\n节点：{latest.node}"
        caption += "\n（非实时画面）"
        return ShotResult(True, jpeg=jpeg, caption=caption, source="onerror")

    def _save(self, shot: ShotResult) -> None:
        try:
            target = settings.shots_dir() / f"shot-{time.strftime('%H%M%S')}.jpg"
            if shot.jpeg:
                target.write_bytes(shot.jpeg)
            post.cleanup_shots(settings.shots_dir(), 24)
        except OSError:
            pass

    def _window_title(self) -> str:
        host = HostConfigSource(self.hub).load()
        return host.window_name if host else ""

    def _done(self, result: ShotResult, cache: bool = True) -> ShotResult:
        self.last_result = result
        return result
