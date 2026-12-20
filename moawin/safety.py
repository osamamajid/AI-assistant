"""Decides which actions must wait for the user's approval.

Two layers:
1. Claude is told to call `request_approval` before anything sensitive
   (sending a message or email, deleting, buying, posting, changing settings).
2. A local guard that does not trust the model: some actions always stop for
   approval, whatever Claude said.
"""
from __future__ import annotations

import re

# Keys that delete things or submit/send in most apps
DANGEROUS_KEYS = {
    ("delete",), ("shift", "delete"), ("command", "backspace"), ("ctrl", "enter"),
    ("command", "enter"), ("command", "delete"), ("ctrl", "shift", "delete"),
    ("alt", "f4"), ("command", "q"),
}

# Typed text that looks like a destructive command
DANGEROUS_TEXT = re.compile(
    r"(\brm\s+-|\brmdir\b|\bdel\s|\berase\s|\bformat\s+[a-z]:|\bmkfs|\bshutdown\b|"
    r"\bdrop\s+(table|database)\b|\bsudo\b|\bReg\s+delete\b|Remove-Item)",
    re.IGNORECASE,
)

ALWAYS_ASK_TOOLS = {"delete_path": "حذف ملف أو مجلد", "send_email": "إرسال إيميل لا يمكن التراجع عنه",
                    "send_message": "إرسال رسالة لا يمكن التراجع عنها",
                    "tidy": "نقل عدة ملفات دفعة واحدة",
                    "power": "سيُغلق كل ما هو مفتوح. احفظ عملك أولًا"}


def needs_approval(name: str, inp: dict, approve_all: bool = False) -> str | None:
    """Return a short Arabic reason if this call must be approved, else None."""
    if approve_all and name not in ("screenshot", "zoom", "cursor_position", "wait"):
        return "وضع «اسألني قبل كل إجراء» مفعّل"
    if name in ALWAYS_ASK_TOOLS:
        return ALWAYS_ASK_TOOLS[name]
    if name == "key":
        from .actions import parse_combo

        combo = tuple(parse_combo(inp.get("text", "")))
        if combo in DANGEROUS_KEYS:
            return f"ضغط مفاتيح قد يحذف أو يرسل أو يغلق: {inp.get('text')}"
    if name == "type" and DANGEROUS_TEXT.search(inp.get("text", "")):
        return "كتابة أمر قد يحذف أو يغيّر النظام"
    if name == "move_path" and inp.get("overwrite"):
        return "نقل ملف مع استبدال ملف موجود"
    return None


def describe(name: str, inp: dict) -> str:
    """One readable Arabic line for the activity log."""
    c = inp.get("coordinate")
    labels = {
        "screenshot": "التقاط صورة للشاشة",
        "zoom": "تكبير جزء من الشاشة",
        "left_click": f"نقرة عند {c}",
        "right_click": f"نقرة يمنى عند {c}",
        "middle_click": f"نقرة وسطى عند {c}",
        "double_click": f"نقرة مزدوجة عند {c}",
        "triple_click": f"نقرة ثلاثية عند {c}",
        "left_click_drag": f"سحب من {inp.get('start_coordinate')} إلى {c}",
        "mouse_move": f"تحريك المؤشر إلى {c}",
        "left_mouse_down": "ضغط زر الفأرة",
        "left_mouse_up": "إفلات زر الفأرة",
        "cursor_position": "قراءة موضع المؤشر",
        "scroll": f"تمرير {inp.get('scroll_direction')} × {inp.get('scroll_amount')}",
        "type": f"كتابة: {str(inp.get('text', ''))[:60]}",
        "key": f"ضغط: {inp.get('text')}",
        "hold_key": f"ضغط مطوّل: {inp.get('text')}",
        "wait": f"انتظار {inp.get('duration')} ث",
        "list_dir": f"عرض محتويات {inp.get('path')}",
        "make_dir": f"إنشاء مجلد {inp.get('path')}",
        "move_path": f"نقل {inp.get('src')} ← {inp.get('dst')}",
        "delete_path": f"حذف {inp.get('path')}",
        "request_approval": f"طلب موافقة: {inp.get('action')}",
    }
    return labels.get(name, name)
