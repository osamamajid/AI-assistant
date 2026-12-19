"""Which window has the keyboard, and giving it back after ours took it (Windows only)."""
from __future__ import annotations

import os
import sys
import time

WIN = sys.platform == "win32"

if WIN:
    import ctypes
    from ctypes import wintypes

    _u = ctypes.WinDLL("user32")
    _u.GetForegroundWindow.restype = wintypes.HWND
    _u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u.SetForegroundWindow.argtypes = [wintypes.HWND]
    _u.IsWindow.argtypes = [wintypes.HWND]
    _u.IsWindowVisible.argtypes = [wintypes.HWND]
    _u.IsIconic.argtypes = [wintypes.HWND]
    _u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _u.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]
    _dwm = ctypes.WinDLL("dwmapi")
    _dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


def current() -> tuple[int, str]:
    """(handle, title) of the window in front."""
    if not WIN:
        return 0, ""
    hwnd = _u.GetForegroundWindow()
    title = ctypes.create_unicode_buffer(300)
    _u.GetWindowTextW(hwnd, title, 300)
    return hwnd or 0, title.value


def is_ours(hwnd: int) -> bool:
    if not WIN or not hwnd:
        return False
    pid = wintypes.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def windows() -> dict[int, str]:
    """Other programs' open windows, front to back: handle -> title."""
    found: dict[int, str] = {}
    if not WIN:
        return found

    def add(hwnd, _):
        cloaked = wintypes.DWORD()  # suspended Store apps keep a hidden "visible" window
        _dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if _u.IsWindowVisible(hwnd) and not cloaked.value and not is_ours(hwnd):
            title = ctypes.create_unicode_buffer(300)
            _u.GetWindowTextW(hwnd, title, 300)
            if title.value:
                found[hwnd] = title.value
        return True

    _u.EnumWindows(_ENUM(add), 0)
    return found


def bring_front(hwnd: int) -> bool:
    """Put a window in front; True once it really is there."""
    if not (WIN and hwnd and _u.IsWindow(hwnd)):
        return False
    for _ in range(10):
        if current()[0] == hwnd:
            return True
        if _u.IsIconic(hwnd):
            _u.ShowWindow(hwnd, 9)
        # Windows only lets the program with the latest input change the front window,
        # so send a mouse move of zero pixels first.
        _u.mouse_event(1, 0, 0, 0, 0)
        _u.SetForegroundWindow(hwnd)
        time.sleep(0.1)
    return current()[0] == hwnd


def give_back(hwnd: int) -> None:
    bring_front(hwnd)
