"""截图后处理：黑图/纯色检测、高质量 JPEG 与慢网尺寸。"""

from PIL import Image

from maapetit_bot.render import screenshot as post


def test_black_image_detected():
    blank, reason = post.is_blank(Image.new("RGB", (1280, 720), (0, 0, 0)))
    assert blank and "黑" in reason


def test_white_image_detected():
    blank, reason = post.is_blank(Image.new("RGB", (1280, 720), (255, 255, 255)))
    assert blank and "白" in reason


def test_uniform_color_detected():
    blank, _ = post.is_blank(Image.new("RGB", (640, 360), (40, 90, 160)))
    assert blank


def test_tiny_image_detected():
    blank, reason = post.is_blank(Image.new("RGB", (4, 4), (10, 10, 10)))
    assert blank and "尺寸" in reason


def test_realistic_image_passes():
    image = Image.new("RGB", (320, 180), (30, 120, 200))
    for x in range(0, 320, 40):
        for y in range(0, 180, 40):
            if (x // 40 + y // 40) % 2:
                for dx in range(40):
                    for dy in range(40):
                        if x + dx < 320 and y + dy < 180:
                            image.putpixel((x + dx, y + dy), (230, 60, 40))
    blank, _ = post.is_blank(image)
    assert not blank


def test_clear_jpeg_full_size_and_slow_link():
    image = Image.new("RGB", (4000, 2000), (20, 40, 80))
    for x in range(0, 4000, 3):
        for y in range(0, 2000, 3):
            image.putpixel((x, y), (x % 255, y % 255, 120))
    import io
    data = post.to_jpeg(image)
    assert len(data) <= post.DIRECT_LIMIT
    with Image.open(io.BytesIO(data)) as decoded:
        assert decoded.format == 'JPEG' and decoded.size == image.size
    slow = post.to_jpeg(image, slow=True)
    assert Image.open(io.BytesIO(slow)).size == (1600, 800)
    assert len(slow) < len(data)


def test_fingerprint_stable():
    image = Image.new("RGB", (100, 60), (1, 2, 3))
    assert post.fingerprint(image) == post.fingerprint(image.copy())


def test_failures_do_not_pause(tmp_path, monkeypatch):
    """连续失败不应再触发 10 分钟冷却（用户要求移除）。"""
    import asyncio

    from maapetit_bot import settings
    from maapetit_bot.core.shots import ShotService
    from maapetit_bot.sources import EventStream, ShotsSource, SourceHub
    from maapetit_bot.win32 import capture as win_capture

    hub = SourceHub(str(tmp_path))
    cfg = settings.Config()
    cfg.ui.screenshot_min_interval_sec = 1
    cfg.ui.screenshot_cache_sec = 1
    service = ShotService(hub, EventStream(hub), ShotsSource(hub), lambda: cfg)
    monkeypatch.setattr(
        win_capture, "capture_screen", lambda *a, **k: win_capture.CaptureResult(False, reason="模拟失败")
    )

    async def run():
        results = [await service.capture(force=True) for _ in range(4)]
        assert all(not r.ok for r in results)
        assert all("暂停" not in (r.reason or "") for r in results)
        assert service.failed == 4

    asyncio.run(run())
