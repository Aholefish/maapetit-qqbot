"""PrintWindow 旁路单帧抓取（PRD §8.2 方案 B）。

硬性约束：不触碰宿主 FramePool，不做 post_screencap，不注入鼠标键盘，
窗口最小化时直接失败而不还原窗口。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from PIL import Image

PW_RENDERFULLCONTENT = 0x00000002
_TITLE_KEYWORDS = ("星布谷地", "petit planet")
_CLASS_KEYWORDS = ("unitywndclass", "unrealwindow")

user32 = ctypes.WinDLL("user32", use_last_error=True) if __import__("sys").platform == "win32" else None
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True) if __import__("sys").platform == "win32" else None


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    rect: tuple[int, int, int, int]  # width, height, left, top
    iconic: bool


@dataclass
class CaptureResult:
    ok: bool
    image: Image.Image | None = None
    reason: str = ""
    elapsed_ms: float = 0.0
    window: WindowInfo | None = None


_DPI_FIXED = False


def ensure_dpi_aware() -> bool:
    """把进程切到 Per-Monitor V2，否则 125%/150% 缩放下只能拿到逻辑分辨率（截图会被裁掉）。"""
    global _DPI_FIXED
    if _DPI_FIXED or user32 is None:
        return bool(_DPI_FIXED)
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wintypes.BOOL
        if fn(ctypes.c_void_p(-4)):
            _DPI_FIXED = True
            return True
    except Exception:
        pass
    try:
        if user32.SetProcessDPIAware():
            _DPI_FIXED = True
            return True
    except Exception:
        pass
    try:
        import ctypes as _ct

        shcore = _ct.WinDLL("shcore")
        if shcore.SetProcessDpiAwareness(2) == 0:  # PROCESS_PER_MONITOR_DPI_AWARE
            _DPI_FIXED = True
            return True
    except Exception:
        pass
    # 即使切换失败，调用方会用 GetDeviceCaps(DESKTOPHORZRES) 兜底拿物理分辨率
    return False


def _fix_dpi() -> None:
    ensure_dpi_aware()


def _window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def find_game_windows() -> list[WindowInfo]:
    """枚举可见窗口，按标题/类名匹配游戏窗口。"""
    if user32 is None:
        return []
    _fix_dpi()
    found: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _callback(hwnd, _lparam):  # noqa: ANN001
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            title = _window_text(hwnd)
            klass = _class_name(hwnd)
            title_hit = any(k in title.lower() for k in _TITLE_KEYWORDS)
            class_hit = any(k in klass.lower() for k in _CLASS_KEYWORDS)
            if not (title_hit or class_hit):
                return True
            rect = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            if width <= 0 or height <= 0:
                return True
            if title_hit and not class_hit and width < 480:
                return True
            found.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    title=title,
                    class_name=klass,
                    rect=(width, height, rect.left, rect.top),
                    iconic=bool(user32.IsIconic(hwnd)),
                )
            )
        except Exception:
            return True
        return True

    user32.EnumWindows(_callback, 0)
    # 有标题命中的优先；其次按面积大者优先
    found.sort(key=lambda w: (not any(k in w.title.lower() for k in _TITLE_KEYWORDS), -(w.rect[0] * w.rect[1])))
    return found


def capture_window(window: WindowInfo, timeout_ms: float = 2000.0) -> CaptureResult:
    """对指定窗口做 PrintWindow 单帧抓取。"""
    import time

    started = time.perf_counter()
    if user32 is None or gdi32 is None:
        return CaptureResult(False, reason="非 Windows 环境，无法抓帧", elapsed_ms=0.0)
    if window.iconic:
        return CaptureResult(False, reason="窗口已最小化", elapsed_ms=0.0, window=window)
    width, height = window.rect[0], window.rect[1]
    if width <= 0 or height <= 0:
        return CaptureResult(False, reason="窗口尺寸为 0", elapsed_ms=0.0, window=window)

    hwnd = window.hwnd
    hdc_window = user32.GetWindowDC(hwnd)
    if not hdc_window:
        return CaptureResult(False, reason="GetWindowDC 失败", elapsed_ms=0.0, window=window)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
    hbitmap = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
    old = gdi32.SelectObject(hdc_mem, hbitmap)
    try:
        ok = user32.PrintWindow(hwnd, hdc_mem, PW_RENDERFULLCONTENT)
        if not ok:
            return CaptureResult(False, reason="PrintWindow 返回失败", elapsed_ms=_ms(started), window=window)
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # 负数 = 自上而下
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0  # BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        lines = gdi32.GetDIBits(hdc_mem, hbitmap, 0, height, buffer, ctypes.byref(info), 0)
        if not lines:
            return CaptureResult(False, reason="GetDIBits 失败", elapsed_ms=_ms(started), window=window)
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")
        return CaptureResult(True, image=image, elapsed_ms=_ms(started), window=window)
    finally:
        try:
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(hbitmap)
            gdi32.DeleteDC(hdc_mem)
        finally:
            user32.ReleaseDC(hwnd, hdc_window)


def capture_screen(virtual: bool = True) -> CaptureResult:
    """全屏抓取（GDI BitBlt 屏幕 DC）。

    不依赖游戏窗口、不需要窗口在前台；截到的是当前显示器画面。
    ``virtual=True`` 时覆盖所有显示器（虚拟桌面）。
    """
    import time

    started = time.perf_counter()
    if user32 is None or gdi32 is None:
        return CaptureResult(False, reason="非 Windows 环境，无法抓帧")
    _fix_dpi()
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return CaptureResult(False, reason="GetDC(屏幕) 失败")
    # DESKTOPHORZRES/DESKTOPVERTRES 是物理像素；DPI 未切换成功时用它兜底，避免只截左上角
    physical_w = gdi32.GetDeviceCaps(hdc_screen, 118)
    physical_h = gdi32.GetDeviceCaps(hdc_screen, 117)
    if virtual:
        left = user32.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
        top = user32.GetSystemMetrics(77)    # SM_YVIRTUALSCREEN
        width = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
        height = user32.GetSystemMetrics(79) # SM_CYVIRTUALSCREEN
    else:
        left = top = 0
        width = user32.GetSystemMetrics(0)
        height = user32.GetSystemMetrics(1)
    if width <= 0 or height <= 0 or (physical_w > width and left <= 0 and top <= 0):
        width = max(width, physical_w) or 1280
        height = max(height, physical_h) or 720
        left = min(left, 0)
        top = min(top, 0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbitmap = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
    old = gdi32.SelectObject(hdc_mem, hbitmap)
    try:
        ok = gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, left, top, 0x00CC0020)
        if not ok:
            return CaptureResult(False, reason="BitBlt 全屏拷贝失败", elapsed_ms=_ms(started))
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        lines = gdi32.GetDIBits(hdc_mem, hbitmap, 0, height, buffer, ctypes.byref(info), 0)
        if not lines:
            return CaptureResult(False, reason="GetDIBits 失败", elapsed_ms=_ms(started))
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")
        return CaptureResult(True, image=image, elapsed_ms=_ms(started))
    finally:
        try:
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(hbitmap)
            gdi32.DeleteDC(hdc_mem)
        finally:
            user32.ReleaseDC(0, hdc_screen)


def capture_frame(prefer_titles: tuple[str, ...] = ()) -> CaptureResult:
    """保留窗口抓帧能力（PrintWindow 优先，失败回落 GDI）。"""
    windows = find_game_windows()
    if not windows:
        return CaptureResult(False, reason="未找到游戏窗口")
    if prefer_titles:
        preferred = [w for w in windows if any(t and t in w.title for t in prefer_titles)]
        windows = preferred + [w for w in windows if w not in preferred]
    result = capture_window(windows[0])
    if result.ok and result.image is not None:
        return result
    # PrintWindow 对 Unity/D3D 窗口常返回 0：退回窗口 DC 的 BitBlt
    return _bitblt_window(windows[0])


def _bitblt_window(window: WindowInfo) -> CaptureResult:
    import time

    started = time.perf_counter()
    width, height = window.rect[0], window.rect[1]
    hdc_window = user32.GetWindowDC(window.hwnd)
    if not hdc_window:
        return CaptureResult(False, reason="GetWindowDC 失败", window=window)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
    hbitmap = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
    old = gdi32.SelectObject(hdc_mem, hbitmap)
    try:
        if not gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_window, 0, 0, 0x00CC0020):
            return CaptureResult(False, reason="BitBlt 窗口拷贝失败", elapsed_ms=_ms(started), window=window)
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(hdc_mem, hbitmap, 0, height, buffer, ctypes.byref(info), 0):
            return CaptureResult(False, reason="GetDIBits 失败", elapsed_ms=_ms(started), window=window)
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")
        return CaptureResult(True, image=image, elapsed_ms=_ms(started), window=window)
    finally:
        try:
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(hbitmap)
            gdi32.DeleteDC(hdc_mem)
        finally:
            user32.ReleaseDC(window.hwnd, hdc_window)


def _ms(started: float) -> float:
    import time

    return round((time.perf_counter() - started) * 1000, 1)
