"""Screen capture and mouse/keyboard control for the computer toolset.

Claude sees screenshots scaled down to at most MAX_EDGE pixels on the long
edge. It answers in that pixel space, so every coordinate is mapped back to
the real (logical) screen before clicking.
"""
from __future__ import annotations

import base64
import io
import os
import platform
import time

MAX_EDGE = int(os.environ.get("MOAWIN_MAX_EDGE", "1280"))  # keeps screenshots well inside the model's image limits

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"

# Names Claude uses (X11 keysym style) -> pyautogui names
KEY_MAP = {
    "return": "enter", "enter": "enter", "kp_enter": "enter",
    "escape": "esc", "esc": "esc",
    "backspace": "backspace", "delete": "delete", "del": "delete",
    "tab": "tab", "space": "space",
    "up": "up", "down": "down", "left": "left", "right": "right",
    "page_up": "pageup", "pageup": "pageup", "prior": "pageup",
    "page_down": "pagedown", "pagedown": "pagedown", "next": "pagedown",
    "home": "home", "end": "end", "insert": "insert",
    "ctrl": "ctrl", "control": "ctrl", "control_l": "ctrl", "control_r": "ctrl",
    "alt": "alt", "alt_l": "alt", "alt_r": "alt", "option": "option",
    "shift": "shift", "shift_l": "shift", "shift_r": "shift",
    "super": "command" if IS_MAC else "win", "super_l": "command" if IS_MAC else "win",
    "meta": "command" if IS_MAC else "win", "win": "win", "cmd": "command",
    "command": "command",
    "caps_lock": "capslock", "print": "printscreen",
    "minus": "-", "plus": "+", "equal": "=", "comma": ",", "period": ".",
    "slash": "/", "backslash": "\\", "semicolon": ";", "apostrophe": "'",
    "bracketleft": "[", "bracketright": "]", "grave": "`",
}


def map_key(name: str) -> str:
    k = name.strip()
    low = k.lower()
    if low in KEY_MAP:
        return KEY_MAP[low]
    if low.startswith("f") and low[1:].isdigit():
        return low  # f1..f24
    return low if len(k) > 1 else k.lower()


def parse_combo(text: str) -> list[str]:
    """'ctrl+shift+t' -> ['ctrl', 'shift', 't'] (pyautogui names)."""
    parts = [p for p in text.replace(" ", "").split("+") if p] or ["+"]
    return [map_key(p) for p in parts]


def _fix_windows_keys() -> None:
    """Map shortcut keys by position. pyautogui looks letters up in the active
    layout, so with an Arabic keyboard Ctrl+V or Ctrl+C silently did nothing."""
    from pyautogui import _pyautogui_win as win

    keys = {c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
    keys.update({"-": 0xBD, "=": 0xBB, ",": 0xBC, ".": 0xBE, "/": 0xBF, ";": 0xBA,
                 "[": 0xDB, "]": 0xDD, "\\": 0xDC, "'": 0xDE, "`": 0xC0})
    win.keyboardMapping.update(keys)


def _send_unicode(text: str) -> None:
    """Type characters directly, whatever keyboard layout is active (Windows)."""
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", UNION)]

    send = ctypes.WinDLL("user32", use_last_error=True).SendInput
    raw = text.encode("utf-16-le")
    for i in range(0, len(raw), 2):
        unit = int.from_bytes(raw[i:i + 2], "little")
        pair = (INPUT * 2)()
        for item, flags in zip(pair, (0x4, 0x4 | 0x2)):  # UNICODE, then UNICODE | KEYUP
            item.type = 1
            item.u.ki = KEYBDINPUT(0, unit, flags, 0, 0)
        if send(2, pair, ctypes.sizeof(INPUT)) != 2:
            raise OSError(f"Windows blocked the typing (error {ctypes.get_last_error()})")
        time.sleep(0.01)


def fit_size(w: int, h: int, max_edge: int = MAX_EDGE) -> tuple[int, int]:
    scale = min(1.0, max_edge / max(w, h))
    return max(1, round(w * scale)), max(1, round(h * scale))


class Screen:
    """Owns the mapping between screenshot pixels and the real screen."""

    def __init__(self) -> None:
        import pyautogui  # imported here so the rest of the app loads without a display

        pyautogui.FAILSAFE = True  # slam the mouse into a corner to abort
        pyautogui.PAUSE = 0.05
        self.gui = pyautogui
        if IS_WIN:
            _fix_windows_keys()
        self.logical_w, self.logical_h = pyautogui.size()
        self.img_w, self.img_h = fit_size(self.logical_w, self.logical_h)
        self.last_image = None  # PIL image of the last screenshot sent

    # ---- coordinates -------------------------------------------------
    def to_screen(self, xy) -> tuple[int, int]:
        x, y = xy
        sx = round(x * self.logical_w / self.img_w)
        sy = round(y * self.logical_h / self.img_h)
        return (min(max(sx, 0), self.logical_w - 1), min(max(sy, 0), self.logical_h - 1))

    # ---- capture -----------------------------------------------------
    def grab(self):
        from PIL import Image
        import mss

        with mss.mss() as sct:
            mon = sct.monitors[1]  # primary monitor
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        # Physical pixels (Retina/HiDPI) -> the size Claude works in
        img = img.resize((self.img_w, self.img_h), Image.LANCZOS)
        self.last_image = img
        return img

    @staticmethod
    def to_png_b64(img) -> str:
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode()

    def screenshot_b64(self) -> str:
        return self.to_png_b64(self.grab())

    def zoom_b64(self, region) -> str:
        from PIL import Image

        x0, y0, x1, y1 = [int(v) for v in region]
        x0, x1 = sorted((max(0, x0), min(self.img_w, x1)))
        y0, y1 = sorted((max(0, y0), min(self.img_h, y1)))
        # Re-capture at full resolution for real detail
        full = self._grab_full()
        fx = full.width / self.img_w
        fy = full.height / self.img_h
        crop = full.crop((int(x0 * fx), int(y0 * fy), int(x1 * fx), int(y1 * fy)))
        w, h = fit_size(crop.width, crop.height)
        if crop.width < w:
            w, h = crop.width, crop.height
        return self.to_png_b64(crop.resize((max(1, w), max(1, h)), Image.LANCZOS))

    def _grab_full(self):
        from PIL import Image
        import mss

        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[1])
            return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    # ---- input -------------------------------------------------------
    def _with_mods(self, mods: str | None, fn):
        keys = parse_combo(mods) if mods else []
        for k in keys:
            self.gui.keyDown(k)
        try:
            fn()
        finally:
            for k in reversed(keys):
                self.gui.keyUp(k)

    def click(self, name: str, inp: dict) -> None:
        if "coordinate" in inp and inp["coordinate"] is not None:
            x, y = self.to_screen(inp["coordinate"])
            self.gui.moveTo(x, y, duration=0.15)
        button = {"left_click": "left", "right_click": "right", "middle_click": "middle",
                  "double_click": "left", "triple_click": "left"}[name]
        clicks = {"double_click": 2, "triple_click": 3}.get(name, 1)
        self._with_mods(inp.get("text"), lambda: self.gui.click(button=button, clicks=clicks, interval=0.08))

    def drag(self, inp: dict) -> None:
        sx, sy = self.to_screen(inp["start_coordinate"])
        ex, ey = self.to_screen(inp["coordinate"])
        self.gui.moveTo(sx, sy, duration=0.15)
        self._with_mods(inp.get("text"), lambda: self.gui.dragTo(ex, ey, duration=0.5, button="left"))

    def scroll(self, inp: dict) -> None:
        if inp.get("coordinate"):
            self.gui.moveTo(*self.to_screen(inp["coordinate"]), duration=0.1)
        amount = int(inp.get("scroll_amount", 3))
        d = inp.get("scroll_direction", "down")

        def go():
            if d in ("up", "down"):
                self.gui.scroll(amount * (1 if d == "up" else -1) * (1 if IS_MAC else 100))
            else:
                self.gui.hscroll(amount * (1 if d == "right" else -1) * (1 if IS_MAC else 100))

        self._with_mods(inp.get("text"), go)

    def type_text(self, text: str) -> None:
        if "\n" not in text:
            if IS_WIN:
                self.gui.failSafeCheck()
                _send_unicode(text)
                return
            if text.isascii():
                self.gui.write(text, interval=0.01)
                return
        # Several lines (Enter could send a chat message), or non-ASCII elsewhere: paste
        import pyperclip

        old = None
        try:
            old = pyperclip.paste()
        except Exception:
            pass
        pyperclip.copy(text)
        self.gui.hotkey("command" if IS_MAC else "ctrl", "v")
        time.sleep(0.2)
        if old is not None:
            try:
                pyperclip.copy(old)
            except Exception:
                pass

    def key(self, text: str, repeat: int = 1) -> None:
        keys = parse_combo(text)
        for _ in range(max(1, min(int(repeat), 100))):
            self.gui.hotkey(*keys)

    def hold_key(self, text: str, duration: float) -> None:
        keys = parse_combo(text)
        for k in keys:
            self.gui.keyDown(k)
        time.sleep(min(float(duration), 300))
        for k in reversed(keys):
            self.gui.keyUp(k)

    def cursor_position(self) -> str:
        x, y = self.gui.position()
        ix = round(x * self.img_w / self.logical_w)
        iy = round(y * self.img_h / self.logical_h)
        return f"X={ix}, Y={iy}"


def run_member(screen: Screen, name: str, inp: dict) -> dict:
    """Execute one computer toolset member. Returns {'image': b64} or {'text': str}."""
    if name == "screenshot":
        return {"image": screen.screenshot_b64()}
    if name == "zoom":
        return {"image": screen.zoom_b64(inp["region"])}
    if name in ("left_click", "right_click", "middle_click", "double_click", "triple_click"):
        screen.click(name, inp)
    elif name == "left_click_drag":
        screen.drag(inp)
    elif name == "mouse_move":
        screen.gui.moveTo(*screen.to_screen(inp["coordinate"]), duration=0.15)
    elif name == "left_mouse_down":
        screen.gui.mouseDown(button="left")
    elif name == "left_mouse_up":
        screen.gui.mouseUp(button="left")
    elif name == "cursor_position":
        return {"text": screen.cursor_position()}
    elif name == "scroll":
        screen.scroll(inp)
    elif name == "type":
        screen.type_text(inp.get("text", ""))
    elif name == "key":
        screen.key(inp.get("text", ""), inp.get("repeat", 1))
    elif name == "hold_key":
        screen.hold_key(inp.get("text", ""), inp.get("duration", 1))
    elif name == "wait":
        time.sleep(min(float(inp.get("duration", 1)), 300))
    else:
        raise ValueError(f"Unknown action: {name}")
    time.sleep(0.25)  # let the UI settle before the next look
    return {"text": "OK"}
