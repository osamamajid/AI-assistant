"""Moawin's desktop UI: a floating frosted-glass pill, with a panel for chat and settings."""
from __future__ import annotations

import math
import os
import re
import time
import sys
import threading
import tkinter as tk
import webbrowser

from PIL import Image, ImageDraw, ImageTk

from . import desk, extras, focus, glass, secret, speech, talk, train, voice
from .agent import MODEL, Agent, Callbacks
from .local_agent import LocalAgent, describe_engine


def rtl(text: str) -> str:
    """Make Arabic lines read right-to-left; Linux Tk also needs the letters joined."""
    if sys.platform == "win32":
        # Windows lays lines out left-to-right: embed as RTL and keep punctuation on the right side
        return "\n".join("\u202b" + re.sub(r"([.:،؛!؟…)▸])(?=\s|$)", "\\1\u200f", line) + "\u202c"
                         if re.search("[\u0600-\u06ff]", line) else line for line in text.split("\n"))
    if sys.platform != "linux":
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        return "\n".join(get_display(arabic_reshaper.reshape(line)) for line in text.split("\n"))
    except Exception:
        return text


ENGINES = {"free": "مجاني على جهازك", "claude": "Claude مدفوع"}
KEYS_PAGE = "https://platform.claude.com/settings/keys"
LANGS = {"ar-SA": "العربية", "en-US": "English"}

INK, MUTE = "#f6f0e8", "#b9aea2"
CARD = glass.hex_of(glass.CARD)
COLORS = {"user": "#ffd9a0", "claude": INK, "note": MUTE, "action": "#c9d8b6", "warn": "#ffab94", "done": "#c9d8b6"}
PREFIX = {"user": "أنت: ", "claude": "معاون: ", "note": "… ", "action": "▸ ", "warn": "⚠ ", "done": "✓ "}
FONT = "Segoe UI"

PILL_W, SLOT, PAD = 84, 78, 14
BUTTONS = ("settings", "stop", "mic", "chat")
PILL_H = SLOT * len(BUTTONS) + PAD * 2
PANEL_W, PANEL_H, GAP = 372, 500, 14
REFRESH_MS = 4000  # how often the glass re-reads what is behind it
FRAME_MS = 50  # animation: 20 frames a second, only while listening, understanding or working
GLOW = {"listen": (255, 217, 160), "think": (255, 236, 205), "work": (201, 216, 182)}


def _shape(win) -> None:
    """Frameless, always on top, with see-through corners."""
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.configure(bg=glass.KEY_HEX)
    if sys.platform == "win32":
        win.attributes("-transparentcolor", glass.KEY_HEX)


def fix_shortcuts(box: tk.Text) -> None:
    """Tk matches Ctrl+V and friends by letter, so they die on an Arabic keyboard; match the key itself."""
    actions = {65: "<<SelectAll>>", 67: "<<Copy>>", 86: "<<Paste>>", 88: "<<Cut>>", 90: "<<Undo>>"}

    def on_key(e):
        if e.keycode in actions and e.keysym.lower() not in "acvxz":
            box.event_generate(actions[e.keycode])
            return "break"

    if sys.platform == "win32":
        box.bind("<Control-KeyPress>", on_key)


class App:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("معاون")
        _shape(self.root)
        self.lang = "ar-SA"
        self.ask_all = False
        self.view: str | None = None  # None | chat | settings
        self.busy = self.listening = self.thinking = self.checking = False
        self._animating = False
        self.hover: str | None = None
        self.last_window = 0
        self.can_listen = voice.available()
        saved = extras._load("settings.json", {})
        self.lang = saved.get("lang") if saved.get("lang") in LANGS else self.lang
        self.ask_all = bool(saved.get("ask_all"))
        speech.auto = bool(saved.get("speak"))
        self.wake = bool(saved.get("wake")) and self.can_listen
        self._wake_run = 0
        train.tell = lambda text: self.log("note", text)
        train.listening = talk.listening = self._training
        train.stopped = talk.stopped = lambda: self.agent._stop.is_set()
        start = os.environ.get("MOAWIN_ENGINE") or saved.get("engine", "free")
        self.engine = start if start in ENGINES else "free"

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.x, self.y = sw - PILL_W - 24, (sh - PILL_H) // 2
        self.root.geometry(f"{PILL_W}x{PILL_H}+{self.x}+{self.y}")
        self.pill = tk.Canvas(self.root, width=PILL_W, height=PILL_H, bg=glass.KEY_HEX, highlightthickness=0,
                              cursor="hand2")
        self.pill.pack()
        self.pill_item = self.pill.create_image(0, 0, anchor="nw")
        for ev, fn in (("<Button-1>", self._press), ("<B1-Motion>", self._drag), ("<ButtonRelease-1>", self._release),
                       ("<Motion>", self._move), ("<Leave>", self._leave), ("<Button-3>", self._menu)):
            self.pill.bind(ev, fn)

        self._build_panel()
        self.agent = self._make_agent()
        self._grab_pill()
        self._hello()
        self.root.after(REFRESH_MS, self._refresh)
        self._watch_focus()
        self._watch_reminders()
        self._hotkey()
        self._start_wake()
        if self.can_listen and voice.backend() == "whisper":  # ready before the first command, not loaded during it
            self.root.after(2500, lambda: threading.Thread(target=voice._model, daemon=True).start())

    # ---- engine ------------------------------------------------------
    def _make_agent(self):
        cb = Callbacks(log=self.log, approve=self.approve, busy=self.set_busy)
        cls = LocalAgent if self.engine == "free" else Agent
        return cls(cb, approve_all=self.ask_all)

    def _hello(self) -> None:
        model = describe_engine() if self.engine == "free" else MODEL
        self.log("note", f"جاهز. المحرك: {ENGINES[self.engine]} ({model}). اكتب أو تحدّث بما تريد. "
                         "لعرض الأوامر: اكتب «مساعدة». "
                         "لإيقاف طارئ: حرّك الفأرة بسرعة إلى زاوية الشاشة.")

    def _set_engine(self, key: str) -> None:
        if key == self.engine:
            return
        if key == "claude" and not secret.available():
            self._ask_key()
            return
        self.agent.reset()
        self.engine = key
        self.agent = self._make_agent()
        self._hello()
        self._draw_chips()
        self._remember()

    def _remember(self) -> None:
        extras._save("settings.json", {"engine": self.engine, "lang": self.lang, "ask_all": self.ask_all,
                                       "speak": speech.auto, "wake": self.wake})

    def _ask_key(self) -> None:
        """Let the user paste their own Anthropic key; it is stored encrypted and never shown."""
        win = tk.Toplevel(self.root)
        win.title("مفتاح Claude")
        win.configure(bg=CARD, padx=24, pady=20)
        win.attributes("-topmost", True)
        win.resizable(False, False)
        for text, color, font in (("مفتاح Claude", "#ffd9a0", (FONT, 14, "bold")),
                                  ("ألصق مفتاحك من حساب Anthropic. الاستخدام مدفوع من رصيدك، ويُرسل Claude "
                                   "لقطات من شاشتك إلى Anthropic أثناء المهمة. يُحفظ المفتاح مشفّرًا على هذا الجهاز.", INK, (FONT, 11))):
            tk.Label(win, text=rtl(text), fg=color, bg=CARD, font=font, wraplength=380, justify="right").pack(anchor="e")
        entry = tk.Entry(win, show="•", width=46, font=(FONT, 11), bg=glass.KEY_HEX, fg=INK, insertbackground=INK)
        entry.pack(pady=12, ipady=6)
        fix_shortcuts(entry)
        problem = tk.Label(win, text="", fg="#ffab94", bg=CARD, font=(FONT, 10))
        problem.pack(anchor="e")

        def save():
            key = entry.get().strip()
            if not key.startswith("sk-ant-"):
                problem.configure(text=rtl("المفتاح يبدأ بـ sk-ant-"))
                return
            try:
                secret.save(key)
            except OSError as e:
                problem.configure(text=rtl(f"تعذّر الحفظ: {e}"))
                return
            win.destroy()
            self._set_engine("claude")

        row = tk.Frame(win, bg=CARD)
        row.pack(anchor="e", pady=(8, 0))
        for label, fn in (("إلغاء", win.destroy), ("صفحة المفاتيح", lambda: webbrowser.open(KEYS_PAGE)), ("حفظ", save)):
            tk.Button(row, text=rtl(label), command=fn, font=(FONT, 11), padx=12).pack(side="left", padx=4)
        entry.bind("<Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())
        entry.focus_force()
        self._key_window = (win, entry, save)

    def _start_wake(self) -> None:
        self._wake_run += 1
        if not self.wake:
            return
        run = self._wake_run

        def called(rest):
            self._ui(self.submit if rest else self._listen_after_wake, *([rest] if rest else []))

        def work():
            try:
                voice.watch(lambda: self.lang, lambda: self.listening or self.busy or speech.speaking(),
                            lambda: run != self._wake_run, called, lambda on: self._ui(self._checking, on))
            except Exception as e:
                self.log("warn", f"توقفت كلمة التنبيه: {e}")

        threading.Thread(target=work, daemon=True).start()

    def _checking(self, on: bool) -> None:
        self.checking = on
        self._draw_pill()

    def _listen_after_wake(self) -> None:
        self.root.bell()
        self.listen()

    def _behind(self, *box):
        return glass.backdrop(*box, own=(self.root, self.panel))

    def _watch_focus(self) -> None:
        """Remember the user's own window, so typing goes there and not into this panel."""
        hwnd, title = focus.current()
        if title and not focus.is_ours(hwnd):
            self.last_window = hwnd
        self.root.after(300, self._watch_focus)

    def _watch_reminders(self) -> None:
        for r in extras.due_reminders():
            self.log("claude", f"تذكير: {r['text']}")
            desk.toast_soon(r["text"])
            self._ask(f"كان موعده {extras.clock(r['due'])}", r["text"], {}, threading.Event(), "تذكير",
                      (("تم", True),), False)
        self.root.after(1000, self._watch_reminders)

    def _hotkey(self) -> None:
        """A shortcut that starts listening from any program (Windows)."""
        if sys.platform != "win32":
            return

        def work():
            import ctypes
            from ctypes import wintypes

            u, msg = ctypes.windll.user32, wintypes.MSG()
            # Ctrl+Alt, no repeat; take the first letter no other program has claimed
            key = next((k for k in "MKJ" if u.RegisterHotKey(None, 1, 0x4003, ord(k))), None)
            if key is None:
                return
            self.hotkey = key
            self.log("note", f"للتحدث من أي برنامج: Ctrl+Alt+{key}")
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:
                    self._ui(self.listen)

        threading.Thread(target=work, daemon=True).start()

    def _give_focus_back(self) -> None:
        if focus.is_ours(focus.current()[0]):
            focus.give_back(self.last_window)

    # ---- the pill ----------------------------------------------------
    def _grab_pill(self) -> None:
        self.pill_bg = self._behind(self.x, self.y, PILL_W, PILL_H)
        self._draw_pill()

    def _draw_pill(self) -> None:
        img = glass.glass(self.pill_bg, PILL_W / 2, glass.PILL_TINT, 0.66)
        for i, name in enumerate(BUTTONS):
            cx, cy = PILL_W / 2, PAD + SLOT * i + SLOT / 2
            active = name == self.view or (name == "mic" and self.listening)
            if active or name == self.hover:
                glass.disc(img, cx, cy, 30, 1.0 if active else 0.45)
            off = (name == "stop" and not self.busy) or (name == "mic" and not self.can_listen)
            glass.icon(img, name, cx, cy, 28, 0.38 if off else 1.0)
        self._pill_still = img
        self._show_frame()
        if self._phase() and not self._animating:
            self._animating = True
            self.root.after(FRAME_MS, self._animate)

    # ---- animation: what Moawin is doing, seen at a glance --------------
    def _phase(self) -> str | None:
        if self.listening:
            return "think" if self.thinking else "listen"
        if self.busy:
            return "work"
        return "think" if self.checking else None

    def _animate(self) -> None:
        if not self._phase():
            self._animating = False
            self._show_frame()
            return
        self._show_frame()
        self.root.after(FRAME_MS, self._animate)

    def _show_frame(self) -> None:
        phase, img = self._phase(), self._pill_still
        if phase:
            img = img.copy()
            self._draw_motion(img, phase, time.monotonic())
        self._pill_photo = ImageTk.PhotoImage(img)
        self.pill.itemconfigure(self.pill_item, image=self._pill_photo)

    def _draw_motion(self, img, phase: str, t: float) -> None:
        """Listening: rings that breathe out and swell with your voice. Understanding or working: a turning arc."""
        k = 2  # drawn at double size, then shrunk, for smooth edges
        slot = BUTTONS.index("stop" if phase == "work" else "mic")
        cx, cy = PILL_W / 2 * k, (PAD + SLOT * slot + SLOT / 2) * k
        layer = Image.new("RGBA", (PILL_W * k, int(SLOT * k)), (0, 0, 0, 0))
        top = (PAD + SLOT * slot) * k
        cy -= top
        d = ImageDraw.Draw(layer)
        color = GLOW[phase]
        if phase == "listen":
            for n in range(2):
                f = (t * 0.9 + n / 2) % 1  # each ring grows and fades, half a beat apart
                rad = (31 + 7 * f) * k
                d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=color + (int(170 * (1 - f)),), width=2 * k)
            voice_level = min(1.0, max(0.0, (voice.LEVEL - 0.003) / 0.04)) ** 0.6
            rad = (30 + 6 * voice_level) * k
            d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=color + (int(120 + 135 * voice_level),),
                      width=int((2 + 2 * voice_level) * k))
        else:
            rad, turn = 33 * k, (t * (300 if phase == "think" else 220)) % 360
            d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=color + (45,), width=3 * k)
            for i in range(10):  # a tail that fades behind the head
                d.arc((cx - rad, cy - rad, cx + rad, cy + rad), turn - i * 9 - 10, turn - i * 9,
                      fill=color + (int(255 * (1 - i / 10)),), width=3 * k)
        layer = layer.resize((PILL_W, int(SLOT)), Image.LANCZOS)
        box = (0, int(PAD + SLOT * slot))
        base = img.crop(box + (PILL_W, box[1] + int(SLOT))).convert("RGBA")
        img.paste(Image.alpha_composite(base, layer).convert(img.mode), box)

    def _button_at(self, y: int) -> str | None:
        i = (y - PAD) // SLOT
        return BUTTONS[i] if 0 <= i < len(BUTTONS) else None

    def _press(self, e) -> None:
        self._from = (e.x_root, e.y_root, self.x, self.y)
        self._dragged = False

    def _drag(self, e) -> None:
        x0, y0, wx, wy = self._from
        dx, dy = e.x_root - x0, e.y_root - y0
        if not self._dragged and abs(dx) + abs(dy) < 6:
            return
        self._dragged = True
        self.x, self.y = wx + dx, wy + dy
        self.root.geometry(f"+{self.x}+{self.y}")
        if self.view:
            self._place_panel()

    def _release(self, e) -> None:
        if self._dragged:
            self._grab_pill()
            if self.view:
                self._grab_panel()
            return
        name = self._button_at(e.y)
        if name in ("chat", "settings"):
            self.show(None if self.view == name else name)
        elif name == "mic":
            self.listen()
        elif name == "stop":
            self.agent.stop()
            speech.stop()

    def _move(self, e) -> None:
        name = self._button_at(e.y)
        if name != self.hover:
            self.hover = name
            self._draw_pill()

    def _leave(self, _e) -> None:
        self.hover = None
        self._draw_pill()

    def _menu(self, e) -> None:
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label=rtl("إغلاق معاون"), command=self.quit)
        m.tk_popup(e.x_root, e.y_root)

    def _refresh(self) -> None:
        """Keep the frosted backdrop close to what is really behind the glass."""
        new = self._behind(self.x, self.y, PILL_W, PILL_H)
        if new.tobytes() != self.pill_bg.tobytes():
            self.pill_bg = new
            self._draw_pill()
        self.root.after(REFRESH_MS, self._refresh)

    # ---- the panel ---------------------------------------------------
    def _build_panel(self) -> None:
        self.panel = tk.Toplevel(self.root)
        self.panel.withdraw()
        _shape(self.panel)
        self.panel.title("معاون")
        c = self.sheet = tk.Canvas(self.panel, width=PANEL_W, height=PANEL_H, bg=glass.KEY_HEX, highlightthickness=0)
        c.pack()
        self.sheet_item = c.create_image(0, 0, anchor="nw")
        self.head = c.create_text(PANEL_W - 26, 34, anchor="e", fill=INK, font=(FONT, 16, "bold"))
        self.status = c.create_text(60, 34, anchor="w", fill=MUTE, font=(FONT, 10), text=rtl("جاهز"))
        c.bind("<Button-1>", self._sheet_click)
        self.panel.bind("<Escape>", lambda e: self.show(None))

        # chat
        self.out = tk.Text(self.panel, bg=CARD, fg=INK, wrap="word", relief="flat", bd=0, highlightthickness=0,
                           font=(FONT, 11), state="disabled", cursor="arrow")
        for k, color in COLORS.items():
            self.out.tag_configure(k, foreground=color, justify="right", spacing3=7)
        self.entry = tk.Text(self.panel, bg=CARD, fg=INK, insertbackground=INK, relief="flat", bd=0,
                             highlightthickness=0, font=(FONT, 12), wrap="word")
        fix_shortcuts(self.entry)
        self.entry.tag_configure("r", justify="right")
        self.entry.bind("<Return>", self._on_enter)
        self.entry.bind("<KeyRelease>", lambda e: self.entry.tag_add("r", "1.0", "end"))
        self.chat_items = [
            c.create_window(30, 76, anchor="nw", window=self.out, width=PANEL_W - 60, height=PANEL_H - 182),
            c.create_window(76, PANEL_H - 78, anchor="nw", window=self.entry, width=PANEL_W - 106, height=48),
        ]

        # settings
        self.set_items, self.chips = [], []
        y = 82
        for title, choices, current, action in (
            ("المحرك", ENGINES, lambda: self.engine, self._set_engine),
            ("الموافقة قبل التنفيذ", {"0": "الخطوات الحساسة", "1": "كل إجراء"},
             lambda: str(int(self.ask_all)), self._set_ask),
            ("لغة الصوت", LANGS, lambda: self.lang, self._set_lang),
            ("الرد بالصوت", {"0": "صامت", "1": "يتكلم"}, lambda: str(int(speech.auto)), self._set_speak),
            ("الاستماع الدائم لكلمة «يا معاون»", {"0": "متوقف", "1": "يعمل"}, lambda: str(int(self.wake)), self._set_wake),
            ("الجلسة", {"new": "جلسة جديدة", "quit": "إغلاق معاون"}, lambda: None, self._session),
        ):
            self.set_items.append(c.create_text(PANEL_W - 30, y, anchor="e", text=rtl(title), fill=MUTE,
                                                font=(FONT, 11)))
            for i, (key, label) in enumerate(choices.items()):
                b = tk.Label(self.panel, text=rtl(label), fg=INK, bg=CARD, font=(FONT, 11), compound="center",
                             bd=0, cursor="hand2")
                b.bind("<Button-1>", lambda e, a=action, k=key: a(k))
                self.set_items.append(c.create_window(PANEL_W - 30 - i * 158, y + 13, anchor="ne", window=b,
                                                      width=150, height=38))
                self.chips.append((b, key, current))
            y += 67
        self._draw_chips()

    def _draw_chips(self) -> None:
        for b, key, current in self.chips:
            b.photo = ImageTk.PhotoImage(glass.chip(150, 38, glass.CARD, key == current()))
            b.configure(image=b.photo)

    def _place_panel(self) -> None:
        left = self.x - PANEL_W - GAP
        self.px = left if left >= 0 else self.x + PILL_W + GAP
        self.py = max(8, min(self.y + PILL_H - PANEL_H, self.root.winfo_screenheight() - PANEL_H - 48))
        self.panel.geometry(f"{PANEL_W}x{PANEL_H}+{self.px}+{self.py}")

    def _grab_panel(self) -> None:
        bg = self._behind(self.px, self.py, PANEL_W, PANEL_H)
        img = glass.glass(bg, 30, glass.PANEL_TINT, 0.84)
        glass.icon(img, "close", 34, 34, 16, 0.8)
        if self.view == "chat":
            glass.inset(img, (16, 62, PANEL_W - 17, PANEL_H - 98), 20)
            glass.inset(img, (64, PANEL_H - 86, PANEL_W - 17, PANEL_H - 18), 22)
            glass.disc(img, 37, PANEL_H - 52, 21, 1.2)
            glass.icon(img, "send", 37, PANEL_H - 52, 20)
        else:
            glass.inset(img, (16, 62, PANEL_W - 17, PANEL_H - 18), 20)
        self._sheet_photo = ImageTk.PhotoImage(img)
        self.sheet.itemconfigure(self.sheet_item, image=self._sheet_photo)

    def show(self, view: str | None) -> None:
        self.view = view
        if view is None:
            self.panel.withdraw()
        else:
            chat = view == "chat"
            for item in self.chat_items:
                self.sheet.itemconfigure(item, state="normal" if chat else "hidden")
            for item in self.set_items:
                self.sheet.itemconfigure(item, state="hidden" if chat else "normal")
            self.sheet.itemconfigure(self.head, text=rtl("معاون" if chat else "الإعدادات"))
            self._place_panel()
            self._grab_panel()
            self.panel.deiconify()
            self.panel.lift()
            if chat:
                self.entry.focus_force()
        self._draw_pill()

    def _sheet_click(self, e) -> None:
        if e.x < 56 and e.y < 56:
            self.show(None)
        elif self.view == "chat" and e.x < 62 and e.y > PANEL_H - 80:
            self.submit()
        elif self.view == "chat" and e.y > PANEL_H - 90:
            self.entry.focus_force()

    # ---- thread-safe UI helpers --------------------------------------
    def _ui(self, fn, *a) -> None:
        self.root.after(0, fn, *a)

    def log(self, kind: str, text: str) -> None:
        if kind == "done" and not text:
            text = "انتهيت."
        if speech.auto and kind in ("claude", "warn"):
            speech.say(text)

        def write():
            self.out.configure(state="normal")
            self.out.insert("end", rtl(PREFIX.get(kind, "") + text.strip()) + "\n", kind)
            self.out.see("end")
            self.out.configure(state="disabled")

        self._ui(write)

    def set_busy(self, busy: bool) -> None:
        def apply():
            self.busy = busy
            self.sheet.itemconfigure(self.status, text=rtl("يعمل…" if busy else self._idle()),
                                     fill="#c9d8b6" if busy else MUTE)
            self._draw_pill()

        self._ui(apply)

    def approve(self, reason: str, detail: str) -> bool:
        """Called from the worker thread; blocks until the user answers."""
        done = threading.Event()
        answer = {"ok": False}
        self._ui(self._ask, reason, detail, answer, done)
        while not done.wait(0.2):
            if self.agent._stop.is_set():
                return False
        return answer["ok"]

    def _ask(self, reason: str, detail: str, answer: dict, done: threading.Event,
             title: str = "يحتاج هذا الإجراء موافقتك",
             buttons: tuple = (("موافق، نفّذ", True), ("لا، أوقف", False)), modal: bool = True) -> None:
        w = 400
        win = tk.Toplevel(self.root)
        win.withdraw()
        _shape(win)
        win.title(title)
        c = tk.Canvas(win, width=w, bg=glass.KEY_HEX, highlightthickness=0)
        c.pack()
        sheet = c.create_image(0, 0, anchor="nw")
        y = 24
        for text, color, font in ((title, "#ffd9a0", (FONT, 14, "bold")),
                                  (detail, INK, (FONT, 12)), (reason, MUTE, (FONT, 10))):
            item = c.create_text(w - 28, y, anchor="ne", text=rtl(text), fill=color, font=font, width=w - 56,
                                 justify="right")
            y = c.bbox(item)[3] + 10
        h = y + 66
        c.configure(height=h)

        def finish(ok):
            answer["ok"] = ok
            if modal:
                win.grab_release()
                self._give_focus_back()
            win.destroy()
            done.set()

        for x, (label, ok) in zip((w - 28, 28 + 160), buttons):
            b = tk.Label(win, text=rtl(label), fg=INK, bg=CARD, font=(FONT, 11, "bold"), compound="center", bd=0,
                         cursor="hand2")
            b.photo = ImageTk.PhotoImage(glass.chip(160, 42, glass.PANEL_TINT, ok))
            b.configure(image=b.photo)
            b.bind("<Button-1>", lambda e, ok=ok: finish(ok))
            c.create_window(x, y + 4, anchor="ne", window=b, width=160, height=42)
        x, top = (win.winfo_screenwidth() - w) // 2, (win.winfo_screenheight() - h) // 2
        win.geometry(f"{w}x{h}+{x}+{top}")
        win.photo = ImageTk.PhotoImage(glass.glass(self._behind(x, top, w, h), 28, glass.PANEL_TINT, 0.9))
        c.itemconfigure(sheet, image=win.photo)
        win.bind("<Escape>", lambda e: finish(False))
        win.deiconify()
        win.lift()
        if modal:
            win.grab_set()
            win.focus_force()
        self.root.bell()

    # ---- actions -----------------------------------------------------
    def _on_enter(self, e):
        if not (e.state & 0x1):  # Shift+Enter = new line
            self.submit()
            return "break"

    def submit(self, text: str | None = None) -> None:
        text = (text if text is not None else self.entry.get("1.0", "end")).strip()
        if not text:
            return
        self.entry.delete("1.0", "end")
        if "sk-ant-" in text:
            self.log("warn", "لا تكتب مفتاح Claude هنا. اختر «Claude مدفوع» من الإعدادات لإدخاله بأمان.")
            return
        speech.stop()
        self.log("user", text)
        if self.agent.running:
            self.log("note", "وصلت تعليماتك الجديدة، سأطبقها في الخطوة التالية.")
        self._give_focus_back()
        self.root.after(250, self.agent.send, text)  # let the other window take the keyboard first

    def listen(self) -> None:
        if self.listening:
            return
        if not self.can_listen:
            self.log("warn", "الصوت غير مثبّت. ثبّته بالأمر: pip install -r requirements-voice.txt")
            self.show("chat")
            return
        self.listening = True
        speech.stop()  # so the microphone does not hear us
        self._draw_pill()

        def work():
            try:
                self._ui(self._set_status, "أسمعك الآن…")
                text = voice.listen(self.lang, lambda: self._ui(self._understanding))
                if text:
                    self._ui(self.submit, text)
                else:
                    self.log("warn", "لم أفهم الكلام. حاول مرة أخرى أو اكتب.")
            except Exception as e:
                self.log("warn", f"تعذّر استخدام الميكروفون: {e}")
            finally:
                self._ui(self._listened)

        threading.Thread(target=work, daemon=True).start()

    def _understanding(self) -> None:
        self.thinking = True
        self._set_status("أفهم الكلام…")
        self._draw_pill()

    def _set_status(self, text: str) -> None:
        self.sheet.itemconfigure(self.status, text=rtl(text))

    def _training(self, on: bool) -> None:
        def apply():
            self.listening = on
            self._set_status("أسمعك الآن…" if on else self._idle())
            self._draw_pill()

        self._ui(apply)

    def _listened(self) -> None:
        self.listening = self.thinking = False
        self._draw_pill()
        self._set_status("يعمل…" if self.busy else self._idle())

    def _idle(self) -> str:
        return "قل: يا معاون" if self.wake else "جاهز"

    def _set_speak(self, key: str) -> None:
        speech.auto = key == "1"
        self._draw_chips()
        self._remember()
        if speech.auto:
            def check():
                if speech.has_voice("ar"):
                    speech.say("سأرد عليك بالصوت.")
                else:
                    self.log("note", speech.NO_ARABIC)
                    self._ui(self.show, "chat")

            threading.Thread(target=check, daemon=True).start()
        else:
            speech.stop()

    def _set_wake(self, key: str) -> None:
        self.wake = key == "1" and self.can_listen
        self._draw_chips()
        self._remember()
        self._start_wake()
        self._set_status(self._idle())
        if self.wake:
            self.log("note", "الميكروفون يعمل الآن باستمرار، والصوت يُعالج على جهازك فقط. قل الأمر في نفس الجملة، مثل: "
                             "«يا معاون افتح الآلة الحاسبة»، وانتظر نحو 5 ثوانٍ. هذا الوضع يستهلك المعالج كلما سمع كلامًا.")
        self._draw_pill()

    def _set_ask(self, key: str) -> None:
        self.ask_all = self.agent.approve_all = key == "1"
        self._draw_chips()
        self._remember()

    def _set_lang(self, key: str) -> None:
        self.lang = key
        self._draw_chips()
        self._remember()

    def _session(self, key: str) -> None:
        if key == "quit":
            self.quit()
            return
        self.agent.reset()
        self.out.configure(state="normal")
        self.out.delete("1.0", "end")
        self.out.configure(state="disabled")
        self.log("note", "بدأت جلسة جديدة.")
        self.show("chat")

    def quit(self) -> None:
        self.agent.stop()
        self._wake_run += 1
        speech.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()  # so the glass lines up with the screen pixels
        # Held until exit: the installer sees it, and a second copy does not start beside the first
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        main.mutex = kernel.CreateMutexW(None, False, "MoawinAssistantRunning")
        if ctypes.get_last_error() == 183:
            ctypes.windll.user32.MessageBoxW(None, "«معاون» مفتوح بالفعل. ابحث عن الشريط على يمين الشاشة.", "معاون",
                                             0x40 | 0x100000 | 0x80000)
            return
    App().run()


if __name__ == "__main__":
    main()
