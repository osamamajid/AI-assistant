"""Keeps the Anthropic API key encrypted for this Windows user (DPAPI). Never logged."""
from __future__ import annotations

import os
import sys

from . import extras

NAME = "claude-key.bin"


def _crypt(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    dll = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = dll.CryptProtectData if protect else dll.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.data, ctypes.c_void_p))


def save(key: str) -> None:
    if sys.platform != "win32":
        raise OSError("استخدم المتغير ANTHROPIC_API_KEY على هذا النظام.")
    extras.DATA.mkdir(exist_ok=True)
    (extras.DATA / NAME).write_bytes(_crypt(key.strip().encode(), True))


def load() -> str | None:
    """The key saved in the app, else None (the SDK then looks at ANTHROPIC_API_KEY itself)."""
    try:
        return _crypt((extras.DATA / NAME).read_bytes(), False).decode()
    except (OSError, ValueError):
        return None


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or load())


def forget() -> str:
    try:
        (extras.DATA / NAME).unlink()
        return "حذفت مفتاح Claude من هذا الجهاز."
    except FileNotFoundError:
        return "لا يوجد مفتاح محفوظ."
