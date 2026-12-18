"""受限的单次启动快捷键，不包含鼠标或任意文本输入。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import re
import sys
import time


class HotkeyError(ValueError):
    pass


def normalize_hotkey(value: str) -> str:
    parts = str(value).replace(' ', '').upper().split('+')
    mods = parts[:-1]
    if (not re.fullmatch(r'F(?:[1-9]|1[0-2])', parts[-1])
            or parts[-1] in ('F5', 'F12') or ('ALT' in mods and parts[-1] == 'F4')
            or len(set(mods)) != len(mods)
            or any(m not in ('CTRL', 'ALT', 'SHIFT') for m in mods)):
        raise HotkeyError('快捷键仅支持 Ctrl/Alt/Shift 与 F1-F12，不能使用 F5、F12 或重复修饰键。')
    return '+'.join([m.title() for m in ('CTRL', 'ALT', 'SHIFT') if m in mods] + [parts[-1]])


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class INPUTUNION(ctypes.Union):
    _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ('data',)
    _fields_ = [('type', wintypes.DWORD), ('data', INPUTUNION)]


def _user32():
    if sys.platform != 'win32':
        raise HotkeyError('启动快捷键仅支持 Windows。')
    api = ctypes.WinDLL('user32', use_last_error=True)
    api.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    api.SendInput.restype = wintypes.UINT
    api.GetAsyncKeyState.argtypes = [ctypes.c_int]
    api.GetAsyncKeyState.restype = wintypes.SHORT
    api.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenInputDesktop.restype = wintypes.HANDLE
    api.SwitchDesktop.argtypes = [wintypes.HANDLE]
    api.SwitchDesktop.restype = wintypes.BOOL
    api.CloseDesktop.argtypes = [wintypes.HANDLE]
    return api


def send_start_hotkey(value: str) -> None:
    hotkey = normalize_hotkey(value)
    api = _user32()
    desktop = api.OpenInputDesktop(0, False, 0x0100)
    if not desktop:
        raise HotkeyError('当前桌面不可用，请解锁电脑并关闭 UAC 安全桌面。')
    try:
        if not api.SwitchDesktop(desktop):
            raise HotkeyError('当前桌面被锁定，未发送按键。')
    finally:
        api.CloseDesktop(desktop)
    mods = {'Ctrl': 0x11, 'Alt': 0x12, 'Shift': 0x10}
    keys = [mods[p] if p in mods else 0x70 + int(p[1:]) - 1 for p in hotkey.split('+')]
    if any(api.GetAsyncKeyState(k) & 0x8000 for k in set(keys + [0x10, 0x11, 0x12, 0x5B, 0x5C])):
        raise HotkeyError('用户正在按住快捷键或修饰键，本次未发送。')

    def emit(key, up=False):
        event = INPUT(type=1, data=INPUTUNION(ki=KEYBDINPUT(wVk=key, dwFlags=2 if up else 0)))
        if api.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT)) != 1:
            raise HotkeyError('Windows 未接受按键，请检查宿主和机器人的权限是否一致。')

    pressed = []
    failed_release = False
    try:
        for key in keys:
            emit(key)
            pressed.append(key)
        time.sleep(0.04)
    finally:
        for key in reversed(pressed):
            try:
                emit(key, True)
            except Exception:
                failed_release = True
        if failed_release:
            raise HotkeyError('按键释放未确认，请在本机检查键盘状态。')
