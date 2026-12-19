"""Frosted-glass drawing: the blurred backdrop, rounded shapes and soft white icons.

Everything is drawn at SS times the final size and scaled down, so edges are
smooth. Pixels outside a shape get the KEY colour, which Windows makes
transparent and click-through.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageGrab

SS = 4
KEY = (1, 2, 3)
KEY_HEX = "#010203"
PILL_TINT = (118, 108, 99)
PANEL_TINT = (50, 44, 39)
CARD = (38, 33, 29)


def hex_of(rgb) -> str:
    return "#%02x%02x%02x" % tuple(rgb)


def backdrop(x: int, y: int, w: int, h: int, own=()) -> Image.Image:
    """What is on the screen behind our windows; `own` are left out of this one capture."""
    if sys.platform == "win32":
        user = ctypes.windll.user32
        user.GetAncestor.restype = wintypes.HWND
        user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        handles = [user.GetAncestor(win.winfo_id(), 2) for win in own]
        try:
            for hwnd in handles:
                user.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
            if handles:
                ctypes.windll.dwmapi.DwmFlush()
                ctypes.windll.dwmapi.DwmFlush()
            return ImageGrab.grab((x, y, x + w, y + h), all_screens=True).convert("RGB")
        except Exception:
            pass
        finally:
            for hwnd in handles:
                user.SetWindowDisplayAffinity(hwnd, 0)
    return Image.new("RGB", (w, h), (60, 52, 45))


def _mask(w: int, h: int, box, r: float) -> Image.Image:
    m = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(m).rounded_rectangle([round(v * SS) for v in box], round(r * SS), fill=255)
    return m.resize((w, h), Image.LANCZOS)


def _ring(w: int, h: int, box, r: float, width: float) -> Image.Image:
    m = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(m).rounded_rectangle([round(v * SS) for v in box], round(r * SS),
                                        outline=255, width=max(1, round(width * SS)))
    return m.resize((w, h), Image.LANCZOS)


def _paint(img: Image.Image, color, mask: Image.Image, alpha: float) -> None:
    img.paste(Image.new("RGB", img.size, color), (0, 0), mask.point(lambda v: min(255, int(v * alpha))))


def _top_light(w: int, h: int) -> Image.Image:
    """White at the top, black at the bottom."""
    return Image.linear_gradient("L").transpose(Image.FLIP_TOP_BOTTOM).resize((w, h))


def glass(bg: Image.Image, radius: float, tint, strength: float) -> Image.Image:
    """A frosted sheet covering bg, with a light rim and transparent corners."""
    w, h = bg.size
    sheet = Image.blend(bg.filter(ImageFilter.GaussianBlur(14)), Image.new("RGB", (w, h), tint), strength)
    _paint(sheet, (255, 255, 255), _top_light(w, h), 0.07)
    box = (0, 0, w - 1, h - 1)
    _paint(sheet, (255, 250, 244), _ring(w, h, box, radius, 1.4), 0.42)
    _paint(sheet, (255, 250, 244), _ring(w, h, box, radius, 5).filter(ImageFilter.GaussianBlur(2)), 0.14)
    shape = _mask(w, h, box, radius)
    out = Image.composite(sheet, bg, shape)
    out.paste(KEY, (0, 0), shape.point(lambda v: 255 if v < 40 else 0))
    return out


def inset(img: Image.Image, box, r: float, color=CARD) -> None:
    """A solid rounded area; a text widget with the same colour sits on it."""
    w, h = img.size
    _paint(img, color, _mask(w, h, box, r), 1.0)
    _paint(img, (255, 250, 244), _ring(w, h, box, r, 1), 0.12)


def disc(img: Image.Image, cx: float, cy: float, r: float, level: float = 1.0) -> None:
    """The highlighted circle behind the active button."""
    w, h = img.size
    box = (cx - r, cy - r, cx + r, cy + r)
    _paint(img, (255, 252, 248), _mask(w, h, box, r), 0.20 * level)
    _paint(img, (255, 252, 248), _ring(w, h, box, r, 1.3), 0.38 * level)


def _icon_mask(name: str, s: int) -> Image.Image:
    """Shapes on a 24-unit grid, drawn large."""
    k = s / 24
    m = Image.new("L", (s, s), 0)
    d = ImageDraw.Draw(m)

    def rr(x0, y0, x1, y1, r, fill=255):
        d.rounded_rectangle((x0 * k, y0 * k, x1 * k, y1 * k), r * k, fill=fill)

    def line(points, width):
        d.line([(x * k, y * k) for x, y in points], fill=255, width=round(width * k), joint="curve")

    if name == "chat":
        rr(2.5, 4, 21.5, 17.5, 5)
        d.polygon([(6 * k, 16 * k), (13 * k, 16 * k), (6.5 * k, 21.8 * k)], fill=255)
        for x in (7.6, 12, 16.4):
            d.ellipse(((x - 1.3) * k, 9.5 * k, (x + 1.3) * k, 12.1 * k), fill=70)
    elif name == "mic":
        rr(8.4, 2, 15.6, 14.4, 3.6)
        d.arc((4.8 * k, 5.2 * k, 19.2 * k, 18.4 * k), 10, 170, fill=215, width=round(1.9 * k))
        rr(11, 18, 13, 21.6, 0.6, 215)
        rr(7.8, 20.4, 16.2, 22.2, 0.9, 215)
    elif name == "settings":
        for y, x in ((6, 15.5), (12, 8.5), (18, 14)):
            rr(2.5, y - 0.95, 21.5, y + 0.95, 0.95, 165)
            d.ellipse(((x - 2.9) * k, (y - 2.9) * k, (x + 2.9) * k, (y + 2.9) * k), fill=255)
    elif name == "stop":
        rr(5, 5, 19, 19, 3.8)
    elif name == "send":
        line([(12, 20), (12, 5)], 2.4)
        line([(5.8, 11), (12, 4.8), (18.2, 11)], 2.4)
    elif name == "close":
        line([(6, 6), (18, 18)], 2.2)
        line([(18, 6), (6, 18)], 2.2)
    return m


def icon(img: Image.Image, name: str, cx: float, cy: float, size: int, level: float = 1.0) -> None:
    """A translucent white icon with a soft glow, brighter at the top."""
    at = (round(cx - size / 2), round(cy - size / 2))
    mask = _icon_mask(name, size * SS).resize((size, size), Image.LANCZOS)
    layer = Image.new("L", img.size, 0)
    layer.paste(mask, at)
    _paint(img, (255, 250, 242), layer.filter(ImageFilter.GaussianBlur(4)), 0.45 * level)
    fade = Image.new("L", img.size, 255)
    fade.paste(_top_light(size, size).point(lambda v: 175 + v * 80 // 255), at)
    _paint(img, (255, 253, 250), ImageChops.multiply(layer, fade), 0.95 * level)


def chip(w: int, h: int, base, selected: bool) -> Image.Image:
    """Background for a small rounded choice button."""
    img = Image.new("RGB", (w, h), base)
    box = (0, 0, w - 1, h - 1)
    _paint(img, (255, 250, 244), _mask(w, h, box, h / 2), 0.26 if selected else 0.07)
    _paint(img, (255, 250, 244), _ring(w, h, box, h / 2, 1.1), 0.45 if selected else 0.14)
    return img
