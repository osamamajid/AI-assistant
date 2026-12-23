"""Instant commands: common requests done directly, without the vision model.

plan("افتح الآلة الحاسبة واحسب 15*24") returns the steps to run, or None when
any part is not understood; the whole request then goes to the model.
"""
from __future__ import annotations

import ast
import datetime
import difflib
import json
import operator
import os
import re
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import extras, focus

_FOLD = str.maketrans("أإآٱةى٠١٢٣٤٥٦٧٨٩٪چگڤپ", "اااا" + "هي" + "0123456789%" + "جكفب")  # and Iraqi letters


def clean(text: str) -> str:
    """Drop vowel marks and stretching; keeps the wording for text we type or search."""
    return re.sub(r"\s+", " ", re.sub("[\u064b-\u0652\u0640\u200e\u200f]", "", text)).strip()


def fold(text: str) -> str:
    """One spelling for matching. Same length as its input, so positions carry over."""
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in text.translate(_FOLD))


def _any(*words: str) -> str:
    return "(?:" + "|".join(sorted((fold(w) for w in words), key=len, reverse=True)) + ")"


@dataclass
class Step:
    label: str                       # shown in the log
    run: Callable                    # run(screen) -> text to show, or None
    name: str = "open"               # action name and input for the approval rules
    inp: dict | None = None
    last: bool = False               # nothing follows, so a window left behind is harmless
    smart: bool = False              # a capable model would do this better


# spoken name -> (Start menu name, what to open when it is not installed)
APPS = {
    "الآلة الحاسبة|الحاسبة|آلة حاسبة|calculator|calc": ("Calculator", "calc.exe"),
    "المفكرة|النوت باد|نوت باد|notepad": ("Notepad", "notepad.exe"),
    "الرسام|paint": ("Paint", "mspaint.exe"),
    "كروم|جوجل كروم|قوقل كروم|chrome|google chrome": ("Google Chrome", "https://www.google.com"),
    "ايدج|إيدج|edge|microsoft edge": ("Microsoft Edge", "https://www.google.com"),
    "المتصفح|الانترنت|browser": (None, "https://www.google.com"),
    "وورد|الوورد|ورد|word|microsoft word": ("Word", "https://docs.google.com/document"),
    "اكسل|إكسل|اكسيل|excel": ("Excel", "https://docs.google.com/spreadsheets"),
    "باوربوينت|بوربوينت|باور بوينت|powerpoint|ppt": ("PowerPoint", "https://docs.google.com/presentation"),
    "اوفيس|أوفيس|office|microsoft office": (None, "https://www.office.com"),
    "اوتلوك|آوتلوك|outlook": ("Outlook (classic)", "https://outlook.live.com"),
    "ون نوت|وننوت|onenote": ("OneNote for Windows 10", "https://www.onenote.com/notebooks"),
    "تيمز|مايكروسوفت تيمز|teams": ("Microsoft Teams", "https://teams.microsoft.com"),
    "كيرسر|كورسر|cursor": ("Cursor", None),
    "سلة المحذوفات|المحذوفات|recycle bin": (None, "shell:RecycleBinFolder"),
    "هذا الكمبيوتر|جهاز الكمبيوتر|هذا الجهاز|my computer|this pc": (None, "shell:MyComputerFolder"),
    "تيليجرام|تلجرام|تليجرام|تلكرام|telegram": ("Telegram", "https://web.telegram.org"),
    "واتساب|واتس اب|الواتس|whatsapp": ("WhatsApp", "https://web.whatsapp.com"),
    "الإعدادات|اعدادات ويندوز|settings": ("Settings", "ms-settings:"),
    "سبوتيفاي|spotify": ("Spotify", "https://open.spotify.com"),
    "لوحة التحكم|control panel": ("Control Panel", "control.exe"),
    "مدير المهام|task manager": ("Task Manager", "taskmgr.exe"),
    "الكاميرا|camera": ("Camera", "microsoft.windows.camera:"),
    "الصور|photos": ("Photos", "ms-photos:"),
    "الساعة|المنبه|clock": ("Clock", "ms-clock:"),
    "المتجر|store|microsoft store": ("Microsoft Store", "ms-windows-store:"),
    "مستكشف الملفات|الملفات|file explorer|explorer": ("File Explorer", "explorer.exe"),
    "فيجوال ستوديو كود|فيجوال ستوديو|في اس كود|vs code|vscode|vs cod|vocode|visual studio code": ("Visual Studio Code", None),
    "موجه الأوامر|command prompt|cmd": ("Command Prompt", "cmd.exe"),
}
SITES = {
    "يوتيوب|اليوتيوب|youtube": "https://www.youtube.com",
    "جوجل|قوقل|كوكل|google": "https://www.google.com",
    "جيميل|البريد|الايميل|gmail": "https://mail.google.com",
    "فيسبوك|الفيس|facebook": "https://www.facebook.com",
    "انستقرام|انستغرام|انستجرام|instagram": "https://www.instagram.com",
    "تويتر|اكس|twitter": "https://x.com",
    "تيك توك|tiktok": "https://www.tiktok.com",
    "خرائط جوجل|الخرائط|google maps|maps": "https://maps.google.com",
    "تقويم جوجل|جوجل كالندر|google calendar": "https://calendar.google.com/calendar/r/agenda",
    "جوجل درايف|قوقل درايف|درايف|google drive": "https://drive.google.com",
    "جوجل دوكس|مستندات جوجل|google docs": "https://docs.google.com/document",
    "جوجل شيت|جوجل شيتس|جداول جوجل|google sheets": "https://docs.google.com/spreadsheets",
    "جوجل سلايدز|عروض جوجل|google slides|google ppt": "https://docs.google.com/presentation",
    "ويكيبيديا|wikipedia": "https://ar.wikipedia.org",
    "github|جيت هاب": "https://github.com",
}
FOLDERS = {
    "التنزيلات|التحميلات|downloads": "Downloads", "المستندات|documents": "Documents",
    "سطح المكتب|desktop": "Desktop", "الموسيقى|music": "Music", "الفيديو|الفيديوهات|videos": "Videos",
    "مجلد الصور|pictures": "Pictures",
}


def _bare(name: str) -> str:
    """Compare names without the article, so 'حاسبة' and 'الحاسبة' match."""
    return " ".join(w[2:] if w.startswith("ال") and len(w) > 4 else w for w in fold(name).split())


def _table(d: dict) -> dict:
    return {_bare(alias): value for names, value in d.items() for alias in names.split("|")}


_APPS, _SITES, _FOLDERS = _table(APPS), _table(SITES), _table(FOLDERS)
_installed: dict[str, str] | None = None


def installed() -> dict[str, str]:
    """Start menu names (lowercase) -> app ids."""
    global _installed
    if _installed is None:
        _installed = {}
        if sys.platform == "win32":
            try:
                out = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                    capture_output=True, timeout=30, creationflags=0x08000000).stdout
                _installed = {a["Name"].lower(): a["AppID"] for a in json.loads(out.decode("utf-8-sig"))}
            except Exception:
                pass
    return _installed


def _browser() -> str | None:
    """The default browser's program file (Windows)."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:
            prog = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog}\shell\open\command") as k:
            exe = re.match(r'"([^"]+)"', winreg.QueryValueEx(k, None)[0]).group(1)
        return exe if os.path.exists(exe) else None
    except (OSError, AttributeError):
        return None


def _open(target: str) -> None:
    if target.startswith("http"):
        # Windows cuts off links over about 2000 characters, unless the browser is started directly
        exe = _browser() if sys.platform == "win32" and len(target) > 1900 else None
        if exe:
            subprocess.Popen([exe, target])
        else:
            webbrowser.open(target)
    elif sys.platform == "win32":
        os.startfile(target)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target])


_BROWSERS = re.compile(r"(Google Chrome|Edge|Firefox|Opera|Brave)$")


def _open_and_wait(target: str, name: str = "", kind: str = "app") -> None:
    """Open something and bring its window to the front, so typing cannot land elsewhere."""
    before = focus.windows()
    _open(target)
    if not focus.WIN:
        time.sleep(3)
        return

    def is_it(title: str) -> bool:
        if kind == "calc":
            return title in CALC_TITLES
        if kind == "site":
            return bool(_BROWSERS.search(title))
        return bool(name) and name.lower() in title.lower()

    start = time.time()
    while time.time() - start < 20:
        time.sleep(0.2)
        now, waited = focus.windows(), time.time() - start
        new = [h for h in now if h not in before]
        pick = next((h for h in new if is_it(now[h])), None)
        if pick is None and kind == "site":  # a new tab in an open browser
            pick = next((h for h, t in now.items() if is_it(t) and before.get(h) != t), None)
        if pick is None and new and waited > 3 and kind != "site":
            pick = new[0]
        if pick is None and (waited > 10 or kind == "calc"):  # it was already open
            pick = next((h for h, t in now.items() if is_it(t)), None)
        if pick and focus.bring_front(pick):
            time.sleep(0.8)
            if focus.current()[0] == pick:
                return
    raise TimeoutError


def _show(url: str) -> None:
    """Open a page and bring the browser to the front if it can be found."""
    try:
        _open_and_wait(url, kind="site")
    except TimeoutError:
        pass


def _find_target(name: str) -> tuple[str, str, str] | None:
    """Spoken name -> (what to open, kind, words in its window title)."""
    name = re.sub("^" + _any("برنامج", "تطبيق", "موقع", "صفحة", "app", "the") + " ", "", name.strip())
    folder = re.sub("^" + _any("مجلد", "ملف", "folder") + " ", "", name)
    key = _bare(name)
    if _bare(folder) in _FOLDERS and (folder != name or key not in _APPS):
        path = extras.folder(_FOLDERS[_bare(folder)])
        return (str(path), "folder", path.name) if path.exists() else None
    for table, kind in ((_APPS, "app"), (_SITES, "site"), (_FOLDERS, "folder")):
        hit = key if key in table else next(
            iter(difflib.get_close_matches(key, table, 1, 0.84) if len(key) > 4 else ()), None)
        if hit is None:
            continue
        if kind == "site":
            return table[hit], "site", ""
        if kind == "folder":
            return str(extras.folder(table[hit])), "folder", extras.folder(table[hit]).name
        start_name, other = table[hit]
        app_id = installed().get(start_name.lower()) if start_name else None
        if app_id:
            return f"shell:AppsFolder\\{app_id}", "calc" if start_name == "Calculator" else "app", start_name
        if not other:
            return None
        kind = "site" if other.startswith("http") else "calc" if start_name == "Calculator" else "app"
        return other, kind, start_name or ""
    apps = installed()
    low = name.lower()
    if len(low) > 2:
        hit = low if low in apps else next(iter(difflib.get_close_matches(low, apps, 1, 0.88)), None)
        if hit:
            return f"shell:AppsFolder\\{apps[hit]}", "app", hit
    if re.fullmatch(r"(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|dev|app|edu|gov|sa|ae|iq|eg)", low):
        return "https://" + low, "site", ""
    return None


# ---- arithmetic ------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_WORDS = ((_any("مقسوم على", "تقسيم على", "تقسيم", "قسمة", "على", "divided by", "÷"), "/"),
          (_any("مضروب في", "ضرب في", "ضرب", "في", "times", "×"), "*"),
          (_any("زائد", "جمع", "plus"), "+"), (_any("ناقص", "طرح", "minus"), "-"))


_ONES = {fold(w): n for n, words in enumerate((
    "", "واحد واحدة", "اثنين اثنان", "ثلاث ثلاثة", "أربع أربعة", "خمس خمسة", "ست ستة", "سبع سبعة", "ثمان ثماني ثمانية",
    "تسع تسعة", "عشر عشرة", "احدعش", "اثنعش", "ثلطعش", "اربعطعش", "خمسطعش", "ستطعش", "سبعطعش", "ثمنطعش", "تسعطعش")) for w in words.split()}
_TENS = {fold(w): n * 10 for n, words in enumerate((
    "", "", "عشرين عشرون", "ثلاثين ثلاثون", "أربعين أربعون", "خمسين خمسون", "ستين ستون", "سبعين سبعون", "ثمانين ثمانون",
    "تسعين تسعون", "مية مئة مائة")) for w in words.split()}
_SPOKEN = re.compile(rf"(?<!\w)(?:({_any(*_ONES)})(?:\s+({_any('عشر', 'عشرة')})|\s+و\s?({_any(*_TENS)}))?|({_any(*_TENS)}))(?!\w)")


def digits(text: str) -> str:
    """Numbers said in words, up to 100 -> digits: 'أربعة وعشرين' -> '24'."""
    def number(m):
        one, teen, ten, alone = m.groups()
        return str(_TENS[alone] if alone else _ONES[one] + (10 if teen else _TENS[ten] if ten else 0))

    return _SPOKEN.sub(number, fold(text))


def expression(text: str) -> str | None:
    """'15% من 2400' or '15 ضرب 24' -> a plain expression, or None if it is not one."""
    s = digits(text)
    s = re.sub(_any("بالمئة", "بالمائة", "بالمية", "في المئة", "في المية", "percent"), "%", s)
    for words, sign in _WORDS:
        s = re.sub(rf"(?<![^\W\d]){words}(?![^\W\d])", sign, s)
    s = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "*", s)
    s = re.sub(r"(?<=\d)[,٬](?=\d{3}(?!\d))", "", s).replace("٫", ".")
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*(?:من|of)\s*(\d+(?:\.\d+)?)", r"(\1/100*\2)", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", s)
    s = re.sub(r"[\s=؟?]+", "", s)
    if not re.fullmatch(r"[\d.+\-*/()]{3,80}", s) or not re.search(r"[+\-*/]", s):
        return None
    try:
        evaluate(s)
    except ZeroDivisionError:
        return s
    except Exception:
        return None
    return s


def evaluate(expr: str) -> float:
    def go(n):
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -go(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](go(n.left), go(n.right))
        raise ValueError(expr)

    return go(ast.parse(expr, mode="eval"))


def _answer(expr: str) -> str:
    value = round(evaluate(expr), 10)
    return str(int(value)) if value == int(value) else str(value)


CALC_TITLES = ("Calculator", "الحاسبة", "الآلة الحاسبة")


def _compute(expr: str, shown: str, in_calculator: bool) -> Step:
    def run(screen):
        try:
            answer = _answer(expr)
        except ZeroDivisionError:
            return "لا يمكن القسمة على صفر."
        if in_calculator:
            if focus.WIN and focus.current()[1] not in CALC_TITLES:
                return f"{shown} = {answer} (لم تكن الآلة الحاسبة في المقدمة، فحسبتها هنا)"
            # The standard calculator ignores operator order, so give it only simple sums
            simple = re.fullmatch(r"\d+[+\-*/]\d+", expr)
            screen.key("escape")
            screen.type_text(expr if simple else answer)
            if simple:
                screen.key("enter")
        return f"{shown} = {answer}"

    return Step(f"حساب {shown}", run)


# ---- understanding ---------------------------------------------------
_POLITE = _any("يا معاون", "معاون", "من فضلك", "لو سمحت", "رجاء", "رجاءً", "ممكن", "please")
_OPEN = _any("افتح لي", "افتحلي", "افتح", "فتح", "افتحي", "شغل لي", "شغل", "ابدأ", "اذهب الى", "روح على", "open", "launch", "start",
             "go to")
_CALC = _any("احسب لي", "احسبلي", "احسب", "حسب", "كم يساوي", "كم ناتج", "كم", "calculate", "compute", "what is")
_FIND = _any("ابحث لي عن", "ابحث عن", "ابحث", "دور على", "search for", "search")
_TYPE = _any("اكتب", "type", "write")
_START = _any("افتح", "شغل", "احسب", "ابحث", "اكتب", "ارفع", "اخفض", "اكتم", "أغلق", "صغر", "التقط", "اضغط", "ابدأ", "ذكرني",
              "رتب", "نظم", "سجل", "انتقل", "اقفل", "كبر", "أنشئ", "أرسل إشعار", "سوي", "open", "create", "calculate", "compute", "search", "type", "write")
_SPLIT = re.compile(rf"\s*(?:[،,.]\s*)?(?:{_any('ثم', 'وبعدين', 'بعدين', 'وبعدها', 'then', 'and then')}\s+و?|"
                    rf"\bو\s?|\band\s+|[،,.]\s+)(?={_START})")
# "Write a message to..." is a task to carry out, not text to type as is
_TASK_TEXT = re.compile("^(?:لي )?" + _any("رسالة", "رساله", "ايميل", "إيميل", "بريد", "مقال", "مقالة", "تقرير", "رد",
                                          "تغريدة", "منشور", "قصيدة", "قصة", "a message", "an email", "a letter",
                                          "a report") + r"\b")
_KEYS = {  # whole phrase -> (label, keys, presses)
    _any("ارفع الصوت", "علي الصوت", "زيد الصوت", "volume up"): ("رفع الصوت", "volumeup", 5),
    _any("اخفض الصوت", "خفض الصوت", "وطي الصوت", "نزل الصوت", "volume down"): ("خفض الصوت", "volumedown", 5),
    _any("اكتم الصوت", "كتم الصوت", "شغل الصوت", "الغي الكتم", "mute", "unmute"): ("كتم الصوت أو إعادته",
                                                                                 "volumemute", 1),
    _any("أوقف الفيديو", "أوقف الموسيقى", "أوقف الأغنية", "شغل الأغنية", "شغل الموسيقى", "كمل الأغنية", "ايقاف مؤقت", "شغل الفيديو", "كمل الفيديو", "pause", "play"):
        ("تشغيل أو إيقاف مؤقت", "playpause", 1),
    _any("المقطع السابق", "الأغنية السابقة", "previous track"): ("المقطع السابق", "prevtrack", 1),
    _any("المقطع التالي", "الأغنية التالية", "next track"): ("المقطع التالي", "nexttrack", 1),
    _any("صغر كل النوافذ", "صغر النوافذ", "اظهر سطح المكتب", "show desktop"): ("إظهار سطح المكتب", "win+d", 1),
    _any("أغلق النافذة", "أغلق البرنامج", "سكر النافذة", "close window", "close the window"):
        ("إغلاق النافذة", "alt+f4", 1),
    _any("انسخ", "copy"): ("نسخ", "ctrl+c", 1), _any("الصق", "paste"): ("لصق", "ctrl+v", 1),
    _any("تراجع", "undo"): ("تراجع", "ctrl+z", 1), _any("حدد الكل", "select all"): ("تحديد الكل", "ctrl+a", 1),
    _any("احفظ", "احفظ الملف", "save"): ("حفظ", "ctrl+s", 1),
    _any("تبويب جديد", "افتح تبويب جديد", "new tab"): ("تبويب جديد", "ctrl+t", 1),
    _any("أغلق التبويب", "سكر التبويب", "close tab"): ("إغلاق التبويب", "ctrl+w", 1),
    _any("حدث الصفحة", "تحديث الصفحة", "refresh"): ("تحديث الصفحة", "f5", 1),
    _any("ارجع للخلف", "الصفحة السابقة", "go back"): ("الصفحة السابقة", "alt+left", 1),
    _any("انزل", "انزل لتحت", "مرر للأسفل", "scroll down"): ("نزول في الصفحة", "pagedown", 1),
    _any("اصعد", "اطلع لفوق", "مرر للأعلى", "scroll up"): ("صعود في الصفحة", "pageup", 1),
    _any("ملء الشاشة", "شاشة كاملة", "full screen"): ("ملء الشاشة", "f11", 1),
    _any("كبر النافذة", "maximize"): ("تكبير النافذة", "win+up", 1),
    _any("اضغط انتر", "اضغط enter", "press enter"): ("ضغط Enter", "enter", 1),
}


HELP = """أنفّذ هذه فورًا:
افتح: برنامج أو موقع أو مجلد أو ملف («افتح ملف السيرة»، «افتح مجلد العقود»، «افتح القرص D»)
افتح وورد أو اكسل أو بوربوينت، افتح مشروع المتجر في VS Code
أنشئ مجلد العقود في المستندات، أنشئ ملف وورد اسمه التقرير واكتب فيه ...
أنشئ جدول اكسل، أنشئ عرض تقديمي، أنشئ مستند جوجل
أرسل إشعار الاجتماع بدأ
أين أنا، انسخ موقعي، الطريق إلى المطار، أقرب صيدلية
افتح تقويم جوجل، أضف اجتماع غدا الساعة 5 في تقويم جوجل
اكتب لأحمد في واتساب: سأتأخر، ثم: أرسل الرسالة. احفظ رقم أحمد 07701234567
ابدأ الإملاء أو «إملاء في وورد»، وللإنهاء: انتهى الإملاء
درّب صوتي (لأفهم كلامك أفضل)
احسب 15% من 2400
ابحث عن طقس بغداد، ابحث عن ملف العقد
رتب التنزيلات، ثم «تراجع عن الترتيب» للرجوع
ذكرني بعد 10 دقائق أن أشرب الماء، ذكرني الساعة 5 أن أتصل
سجل ملاحظة ...، اقرأ ملاحظاتي
ابحث في يوتيوب عن وصفة كبسة، شغل أغنية ... في يوتيوب
افتح ايميلاتي، الايميلات الجديدة، ابحث في الايميل عن الفاتورة
احفظ ايميل أحمد ahmed@example.com
اكتب ايميل إلى أحمد بعنوان الاجتماع نصه نلتقي غدا
اكتب ايميل إلى أحمد عن تأجيل الاجتماع (يكتبه النموذج)، ثم: أرسل الايميل
اقرأ هذه الصفحة، لخص الصفحة، اسكت
أوقف الفيديو، المقطع التالي، قدم 30 ثانية، رجع 10 ثواني، الصوت 50
وضع العمل، وضع الراحة، روتيناتي
أنشئ روتين وضع الدراسة: افتح يوتيوب ثم افتح المفكرة
ملخص الصباح
سجل موعد طبيب الأسنان غدا الساعة 5، مواعيدي، الغ موعد طبيب الأسنان
تابع مع أحمد بعد 3 أيام بخصوص العرض، متابعاتي
انتقل إلى كروم، تبويب جديد، حدث الصفحة، انزل، اصعد
ارفع أو اخفض الصوت أو السطوع، اكتم الصوت
كم البطارية، كم الساعة، ما التاريخ، التقط صورة للشاشة
اكتب ...، انسخ، الصق، احفظ، أغلق النافذة
اقفل الشاشة، أطفئ الكمبيوتر، أعد تشغيل الكمبيوتر"""

_SAY = {  # whole phrase -> (label, what to run, name for the approval rules)
    _any("مساعدة", "المساعدة", "ماذا تستطيع أن تفعل", "ماذا تستطيع", "الأوامر", "شنو تكدر تسوي", "help"):
        ("عرض الأوامر", lambda: HELP, "wait"),
    _any("كم البطارية", "البطارية", "كم نسبة البطارية", "كم الشحن", "نسبة الشحن", "battery"):
        ("البطارية", extras.battery, "wait"),
    _any("ما التاريخ", "كم التاريخ", "ما هو التاريخ", "تاريخ اليوم", "ما تاريخ اليوم", "what is the date"):
        ("التاريخ", lambda: f"اليوم {datetime.date.today():%Y-%m-%d}", "wait"),
    _any("ارفع السطوع", "زيد السطوع", "زد السطوع", "brightness up"):
        ("رفع السطوع", lambda: extras.brightness(20), "brightness"),
    _any("اخفض السطوع", "خفض السطوع", "قلل السطوع", "نزل السطوع", "brightness down"):
        ("خفض السطوع", lambda: extras.brightness(-20), "brightness"),
    _any("اقفل الشاشة", "قفل الشاشة", "اقفل الكمبيوتر", "اقفل الجهاز", "lock the screen", "lock screen"):
        ("قفل الشاشة", extras.lock, "lock"),
    _any("أطفئ الشاشة", "اطفي الشاشة", "اطفئ الشاشة", "طفي الشاشة", "طفيلي الشاشة", "turn off the screen", "screen off"):
        ("إطفاء الشاشة (تعود بتحريك الفأرة)", extras.screen_off, "screen"),
    _any("أطفئ الكمبيوتر", "اطفي الكمبيوتر", "اطفئ الجهاز", "اطفي الجهاز", "أوقف تشغيل الكمبيوتر", "اطفئ الحاسبة",
         "اطفي الحاسبة", "shut down", "shutdown"):
        ("إطفاء الكمبيوتر الآن", lambda: extras.power(False), "power"),
    _any("أعد تشغيل الكمبيوتر", "أعد تشغيل الجهاز", "اعادة تشغيل الكمبيوتر", "اعادة تشغيل الجهاز", "restart"):
        ("إعادة تشغيل الكمبيوتر الآن", lambda: extras.power(True), "power"),
    _any("تراجع عن الترتيب", "الغ الترتيب", "الغي الترتيب", "رجع الملفات", "undo tidy"):
        ("إعادة الملفات إلى أماكنها", extras.undo_tidy, "undo_tidy"),
    _any("تذكيراتي", "ما هي تذكيراتي", "اعرض التذكيرات", "my reminders"):
        ("التذكيرات", extras.list_reminders, "wait"),
    _any("الغ التذكيرات", "الغي التذكيرات", "احذف التذكيرات", "الغ كل التذكيرات", "cancel reminders"):
        ("إلغاء كل التذكيرات", extras.clear_reminders, "clear_reminders"),
    _any("اقرأ ملاحظاتي", "ملاحظاتي", "اعرض ملاحظاتي", "my notes"): ("الملاحظات", extras.read_notes, "wait"),
}
_REMIND = _any("ذكرني", "فكرني", "نبهني", "remind me")
_TIMER = _any("مؤقت", "اضبط مؤقت", "اضبط مؤقتا", "شغل مؤقت", "تايمر", "timer", "set a timer for")
_NOTE = _any("سجل ملاحظة", "اكتب ملاحظة", "دون ملاحظة", "ملاحظة", "take a note", "note")
_TIDY = _any("رتب", "نظم", "organize", "tidy")
_GOTO = _any("انتقل الى", "انتقل ل", "ارجع الى", "حول الى", "اظهر", "switch to")
_FILE = _any("ابحث عن ملف", "ابحث لي عن ملف", "دور على ملف", "وين ملف", "أين ملف", "اين ملف", "find file", "find the file")
_OPEN_FILE = _any("افتح ملف", "افتح الملف", "open file", "open the file")
_NUM = {fold(w): n for n, words in enumerate((
    "", "واحد واحدة", "اثنين اثنان", "ثلاث ثلاثة", "أربع أربعة", "خمس خمسة", "ست ستة", "سبع سبعة", "ثمان ثماني ثمانية",
    "تسع تسعة", "عشر عشرة")) for w in words.split()}
_NUM.update({fold("عشرين"): 20, fold("ثلاثين"): 30, fold("أربعين"): 40, fold("خمسين"): 50, fold("خمسة عشر"): 15})
_UNITS = {_any("ثانية", "ثواني", "ثوان", "seconds", "second"): 1,
          _any("دقيقة", "دقائق", "دقايق", "minutes", "minute", "min"): 60,
          _any("ساعة", "ساعات", "hours", "hour"): 3600,
          _any("يوم", "أيام", "ايام", "days", "day"): 86400,
          _any("أسبوع", "اسبوع", "أسابيع", "اسابيع", "weeks", "week"): 7 * 86400}
_AFTER = _any("بعد", "in", "after")


def duration(s: str) -> tuple[int, int] | None:
    """Folded text starting with a length of time -> (seconds, characters used)."""
    total = pos = 0
    words = "|".join(sorted(_NUM, key=len, reverse=True))
    while True:
        rest = s[pos:]
        lead = re.match(r"\s*(?:و\s*|and\s+)?" if total else r"\s*", rest).end()
        part = rest[lead:]
        got = None
        m = re.match(rf"({fold('نصف')}|{fold('نص')}|{fold('ربع')}|{fold('ثلث')})(\s+{fold('ساعة')})?\b", part)
        if m and (m.group(2) or total >= 3600):
            got = {fold("ربع"): 900, fold("ثلث"): 1200}.get(m.group(1), 1800), m.end()
        for word, secs in (("دقيقتين", 120), ("ساعتين", 7200), ("ثانيتين", 2), ("يومين", 2 * 86400),
                           ("اسبوعين", 14 * 86400), ("شهر", 30 * 86400), ("شهرين", 60 * 86400)):
            m = re.match(fold(word) + r"\b", part)
            if m:
                got = secs, m.end()
        for unit, size in _UNITS.items():
            m = re.match(rf"(?:(\d+|{words})\s*)?{unit}\b", part)
            if m and got is None and (m.group(1) or not total):
                n = m.group(1)
                got = (1 if not n else int(n) if n.isdigit() else _NUM[n]) * size, m.end()
        if got is None:
            return (total, pos) if 0 < total <= 366 * 86400 else None
        total += got[0]
        pos += lead + got[1]


def _clock_time(s: str) -> tuple[float, int] | None:
    """Folded 'الساعة 5:30 مساء' at the start -> (next time it happens, characters used)."""
    m = re.match(rf"\s*(?:{_any('الساعة', 'على الساعة', 'at')})\s*(\d{{1,2}})(?:[:.](\d\d))?"
                 rf"(?:\s*({_any('صباحا', 'الصبح', 'am')})|\s*({_any('مساء', 'مساءً', 'العصر', 'الليل', 'pm')}))?(?!\w)", s)
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        return None
    h, mins = int(m.group(1)), int(m.group(2) or 0)
    hours = [h] if h > 12 or h == 0 else [h % 12] if m.group(3) else [h % 12 + 12] if m.group(4) else [h % 12, h % 12 + 12]
    now = datetime.datetime.now()
    times = [now.replace(hour=x, minute=mins, second=0, microsecond=0) + datetime.timedelta(days=d)
             for x in hours for d in (0, 1)]
    return min(t for t in times if t > now).timestamp(), m.end()


def _hour_digits(raw: str) -> str:
    """'الساعة ثمانية' -> 'الساعة 8', as people say the hour in words."""
    def digit(m):
        n = _NUM.get(fold(m.group(2)))
        return f"{m.group(1)}{n}" if n and n <= 12 else m.group(0)

    words = "|".join(sorted((w for w in _NUM if w), key=len, reverse=True))
    out, at = [], 0
    for m in re.finditer(rf"((?:^|\s)(?:ال)?ساع[ةه]\s+)({words})(?!\S)", fold(raw)):  # same length: keep raw's spelling
        out += [raw[at:m.start(2)], digit(m)[len(m.group(1)):]]
        at = m.end()
    return "".join(out) + raw[at:]


def _reminder(raw: str) -> Step | None:
    """What follows 'ذكرني': a time then the text, or the text then a time."""
    raw = _hour_digits(raw)
    s = fold(raw)
    due = text = None
    for m in re.finditer(rf"(?:^|\s)(?:{_AFTER}\s+|(?={_any('الساعة', 'على الساعة', 'at')}\s*\d))", s):
        if "بعد" in m.group() or re.search("in|after", m.group()):
            got = duration(s[m.end():])
            when = got and time.time() + got[0]
        else:
            got = _clock_time(s[m.end():])
            when = got and got[0]
        if got:
            end = m.end() + got[1]
            if m.start() == 0 or not s[end:].strip(" .!؟?،"):
                due, text = when, raw[end:] if m.start() == 0 else raw[:m.start()]
                break
    if due is None:  # 'غدا الساعة 9 أن ...', 'يوم الأحد أن ...'
        from . import office

        try:
            due, text = office.when(raw, 9) or (None, None)
        except ValueError as e:
            return Step("تذكير", lambda _s, e=str(e): e, "wait")
    if due is None:
        return None
    text = text.strip(" .،:")
    text = re.sub(rf"^(?:أن|ان|بأن|بان|عن|to|that)\s+", "", text) or "انتهى الوقت"

    def run(_screen):
        extras.add_reminder(due, text)
        return f"سأذكّرك الساعة {extras.clock(due)}: {text}"

    return Step(f"تذكير الساعة {extras.clock(due)}: {text}", run, "reminder")


def _tidy_step(where: str) -> Step | None:
    key = _bare(re.sub("^(?:" + _any("لي", "ملفات", "الملفات", "في", "مجلد", "ملفات مجلد", "the", "my") + " )+", "", where))
    if key not in _FOLDERS:
        return None
    path = extras.folder(_FOLDERS[key])
    files = extras.tidy_plan(path) if path.is_dir() else []
    if not files:
        return Step(f"ترتيب {where}", lambda _s: "لا توجد ملفات تحتاج ترتيبًا هنا.", "wait")
    kinds = "، ".join(dict.fromkeys(kind for _, kind in files))
    return Step(f"نقل {len(files)} ملفًا داخل {path} إلى مجلدات حسب النوع: {kinds}. المجلدات الموجودة لا تتغير.",
                lambda _s: extras.tidy(path, files), "tidy")


def _goto_step(name: str) -> Step | None:
    key = _bare(name)
    want = (_APPS.get(key) or (None,))[0] or name

    def run(_screen):
        hit = next((h for h, t in focus.windows().items() if want.lower() in t.lower()), None)
        if hit is None:
            return f"{name} غير مفتوح. قل: افتح {name}."
        if not focus.bring_front(hit):
            raise RuntimeError(f"لم أستطع إظهار {name} في المقدمة.")

    return Step(f"الانتقال إلى {name}", run)


def _key_step(label: str, keys: str, presses: int) -> Step:
    def run(screen):
        if not keys.startswith(("volume", "play", "next", "prev", "win")) and focus.is_ours(focus.current()[0]):
            return "لا توجد نافذة أخرى في المقدمة. انقر على البرنامج المطلوب أولًا ثم كرر الأمر."
        screen.key(keys, presses)

    return Step(label, run, "key", {"text": keys})


def _type_step(text: str) -> Step:
    def run(screen):
        hwnd, title = focus.current()
        if focus.WIN and (not hwnd or focus.is_ours(hwnd)):
            return "لا أعرف أين أكتب. انقر داخل المكان المطلوب أولًا ثم كرر الأمر."
        screen.type_text(text)

    return Step(f"كتابة: {text[:60]}", run, "type", {"text": text})


def _screenshot(screen) -> str:
    folder = Path.home() / "Pictures"
    folder.mkdir(exist_ok=True)
    path = folder / f"moawin-{datetime.datetime.now():%Y%m%d-%H%M%S}.png"
    screen._grab_full().save(path)
    return f"حفظت الصورة في {path}"


def _clause(raw: str, after_calc: bool) -> tuple[Step, str] | None:
    """One request -> (step, kind)."""
    s = fold(raw)
    whole = s.rstrip(" .!؟?،")
    for pattern, (label, keys, presses) in _KEYS.items():
        if re.fullmatch(pattern, whole):
            return _key_step(label, keys, presses), "key"
    if re.fullmatch(_any("التقط صورة للشاشة", "صور الشاشة", "لقطة شاشة", "سكرين شوت", "take a screenshot",
                         "screenshot"), whole):
        return Step("التقاط صورة للشاشة", _screenshot, "screenshot"), "shot"
    if re.fullmatch(_any("كم الساعة", "كم الساعة الآن", "الساعة كم", "what time is it"), whole):
        return Step("الوقت", lambda _s: f"الساعة الآن {datetime.datetime.now():%H:%M}", "wait"), "time"

    from . import daily, desk, office, talk, train

    got = train.parse(whole) or talk.parse(raw) or desk.parse(raw) or office.parse(raw) or daily.parse(raw)
    if got:
        return got
    for pattern, (label, fn, name) in _SAY.items():
        if re.fullmatch(pattern, whole):
            return Step(label, lambda _s, fn=fn: fn(), name), "say"
    m = re.match(_REMIND + r"\s+(?=\S)", s)
    if m:
        step = _reminder(raw[m.end():])
        return (step, "remind") if step else None
    m = re.match(_TIMER + r"\s+(?:لمده\s+|ل(?=\d))?(?=\S)", s)
    if m:
        got = duration(s[m.end():])
        step = got and not whole[m.end() + got[1]:].strip() and _reminder(fold("بعد ") + raw[m.end():].rstrip(" .!"))
        return (step, "remind") if step else None
    m = re.match(_NOTE + r"[\s:،]+(?=\S)", s)
    if m:
        return Step("تسجيل ملاحظة", lambda _s, t=raw[m.end():]: extras.add_note(t), "note"), "note"
    m = re.match(_TIDY + r"\s+(?=\S)", s)
    if m:
        step = _tidy_step(whole[m.end():])
        return (step, "tidy") if step else None
    m = re.match(_GOTO + r"\s*(?=\S)", s)
    if m:
        return _goto_step(raw[m.end():].rstrip(" .!؟?،")), "goto"
    for pattern, open_it in ((_FILE, False), (_OPEN_FILE, True)):
        m = re.match(pattern + r"\s+(?=\S)", s)
        if m and not (open_it and _bare(whole[m.end():]) in _FOLDERS):
            words = whole[m.end():].split()
            return Step(f"البحث عن ملف: {raw[m.end():]}",
                        lambda _s: extras.show_files(words, fold, open_it, _open)), "file"

    m = re.match(_TYPE + r"\s+(?=\S)", s)
    if m:
        text = raw[m.end():]
        place = re.search(rf"\s{_any('في', 'على', 'in')}\s+(.+)$", fold(text))
        if _TASK_TEXT.match(fold(text)) or (place and _bare(place.group(1).rstrip(" .")) in {**_APPS, **_SITES}):
            return None
        return _type_step(text), "type"
    m = re.match(_FIND + r"\s+(?=\S)", s)
    if m:
        query, site = raw[m.end():].rstrip(" .؟?"), "https://www.google.com/search?q="
        where = re.search(rf"\s{_any('في', 'على', 'on', 'in')}\s+(\S+)$", fold(query))
        if where and _bare(where.group(1)) in _SITES:
            url = _SITES[_bare(where.group(1))]
            if "youtube" in url:
                site = "https://www.youtube.com/results?search_query="
            elif "www.google" not in url:
                return None
            query = query[:where.start()]
        url = site + urllib.parse.quote(query)
        return Step(f"البحث عن: {query}", lambda _s: _show(url)), "site"
    m = re.match(f"(?:{_CALC})?" + r"\s*", s)
    expr = expression(whole[m.end():])
    if expr:
        shown = clean(raw)[m.end():].rstrip(" .!؟?=،")
        return _compute(expr, shown, after_calc), "sum"
    m = re.match(_OPEN + r"\s+(?=\S)", s)
    if m:
        found = _find_target(whole[m.end():])
        if found:
            target, kind, title = found
            name = raw[m.end():].rstrip(" .!؟?،")

            def run(_screen):
                try:
                    _open_and_wait(target, title, kind)
                except TimeoutError:
                    if step.last:
                        return f"طلبت فتح {name}. إن لم تره فقد تكون نافذته خلف نوافذ أخرى."
                    raise RuntimeError(f"طلبت فتح {name} لكن لم أر نافذته في المقدمة، فتوقفت.") from None

            step = Step(f"فتح {name}", run)
            return step, kind
    return None


# Words the recognizer often gets one letter wrong
_HEARD = {fold(w): w for w in ("الصوت", "السطوع", "الحاسبة", "المفكرة", "التنزيلات", "المستندات", "النافذة", "التبويب",
                               "يوتيوب", "الفيديو", "الصفحة", "البطارية", "الشاشة", "مواعيدي", "ايميلاتي", "متابعاتي",
                               "تذكيراتي", "ملاحظاتي", "روتيناتي", "الساعة", "افتح", "اخفض", "ابحث", "ذكرني",
                               "مجلد", "إشعار", "صيدلية", "تقويم", "تقديمي", "جوجل", "اكسل", "بوربوينت", "افتحلي", "اجتماع",
                               "واتساب", "الإملاء", "موقعي")}
# What the recognizer really wrote for these words in tests with a noisy microphone
_HEARD_AS = {fold(k): v for k, v in {"اكتح": "افتح", "اتتح": "افتح", "اتحلي": "افتحلي", "التحلي": "افتحلي", "أنشأ": "أنشئ",
                                     "مدلد": "مجلد", "سنو": "شنو", "شنوا": "شنو"}.items()}


def _mend(text: str) -> str:
    """Replace misheard command words by the nearest known one."""
    text = re.sub(r"\b(و?اكتب)[.،:]\s+", r"\1 ", text)  # a pause after "write" comes back as a full stop
    text = re.sub(r"\bوحسب(?=\s+\d)", "واحسب", text)  # "and compute" loses its first letter when spoken fast
    text = re.sub(r"\bوكتب(?=\s+\S)", "واكتب", text)  # and so does "and write"
    from . import train

    out, learned = [], {**_HEARD_AS, **train.fixes()}
    for word in text.split(" "):
        bare = re.sub(r"\W", "", fold(word))
        if bare in learned:
            out.append(learned[bare])
            continue
        near = difflib.get_close_matches(bare, _HEARD, 1, 0.8) if len(bare) >= 4 and bare not in _HEARD else ()
        out.append(_HEARD[near[0]] if near else word)
    return " ".join(out)


# Iraqi and other spoken forms -> the wording of the commands. Tried only when a request is not understood as it is.
_DIALECT = [(re.compile(rf"(^|\s(?:{_any('ثم', 'بعدين', 'وبعدين')})\s+|\sو)(?:{_any(*said.split('|'))})(?!\w)"), fold(means))
            for said, means in {
    "اريدك|اريد منك|اريدك ان|اريد|اريد ان|تكدر|تقدر|هسه|هسة|يلا|عيني|حبيبي|اخوي|خوية|بدي|عايز|عاوز": "",
    "شنو مواعيدي اليوم|شنو عندي مواعيد اليوم": "مواعيد اليوم",
    "شنو مواعيدي|شنو هي مواعيدي|شنو عندي مواعيد|شكو عندي مواعيد|وش مواعيدي|ايش مواعيدي|شو مواعيدي": "مواعيدي",
    "بيش الساعة|الساعة بيش|شكد الساعة|الساعة شكد|شكد صارت الساعة|كم صارت الساعة": "كم الساعة",
    "شكد البطارية|شكد الشحن|شكد باقي شحن|شكد بقى شحن": "كم البطارية",
    "شنو التاريخ|شنو تاريخ اليوم|شكد التاريخ": "ما التاريخ",
    "وين اني|اني وين|وين احنا|وين موقعي|شنو موقعي": "اين انا",
    "طفي الحاسبة|طفيلي الحاسبة|طفي الجهاز|طفي الكمبيوتر|طفي اللابتوب": "اطفئ الكمبيوتر",
    "رستر الحاسبة|رستر الجهاز|سوي رستر|سوي ريستارت": "اعد تشغيل الكمبيوتر",
    "افتحلي|فتحلي|تفتح|تفتحلي|تفتح لي|فتح لي": "افتح",
    "سد|سدلي|سد لي|تسد|سكر|سكرلي|تسكر|تغلق|اغلقلي": "اغلق",
    "اكتبلي|كتبلي|تكتب|تكتبلي|تكتب لي": "اكتب", "تحسب|تحسبلي|حسبلي": "احسب",
    "دورلي|دور لي|دورلي على|دور لي على|دورلي عن|تدور|تدور على|تدورلي على|تبحث عن|ابحثلي عن": "ابحث عن",
    "شغللي|شغلي|تشغل|تشغللي": "شغل", "تسوي|تسويلي|تسوي لي|اعمللي|تعمل لي|تنشئ": "انشئ",
    "دزلي|دز|تدز|طرش|ترسل|ترسللي": "ارسل", "تذكرني|ذكريني": "ذكرني", "ضيف|ضيفلي|تضيف|ضيف لي": "اضف",
    "شلون الجو|شلون الطقس|الجو شلون|شنو الجو|شكو جو|شكد الحرارة|شكد درجة الحرارة|كيف الجو|كيف الطقس": "ابحث عن الطقس اليوم",
    "سجللي|تسجل|تسجللي": "سجل", "صورلي الشاشة|صور لي الشاشة|تصور الشاشة": "صور الشاشة",
    "عليلي الصوت|علي صوت|ارفعلي الصوت|ترفع الصوت": "ارفع الصوت",
    "نصي الصوت|نصيلي الصوت|نصي صوت|وطيلي الصوت|تنصي الصوت": "اخفض الصوت",
    "علي السطوع|زيدلي السطوع|زيد الاضاءة|علي الاضاءة": "ارفع السطوع",
    "نصي السطوع|نصي الاضاءة|قلل الاضاءة": "اخفض السطوع",
}.items()]


def dialect(text: str) -> str:
    """Put the first words of each request into the usual wording."""
    for _ in range(3):  # 'اريدك هسه تفتح' takes a few rounds
        before = text
        for pattern, means in _DIALECT:
            m = pattern.search(fold(text))
            if m:
                rest = text[m.end():]
                text = text[:m.end(1)] + (means + rest if means else rest.lstrip())
        if text == before:
            break
    text = text.strip()
    m = re.search(rf"(?<!\w)(?:ورا|وره)(?=\s+(?:\d|{_any('ساعة', 'نص', 'ربع', 'دقيقة')}))", fold(text))
    return text[:m.start()] + "بعد" + text[m.end():] if m else text


# Short commands that do no harm when guessed wrong. Nothing here sends, closes, deletes, types or turns anything off.
_SHORT = ("شكد الساعة", "كم البطارية", "ما التاريخ", "مواعيدي", "ما هي مواعيدي", "شنو مواعيدي", "مواعيد اليوم", "متابعاتي", "تذكيراتي",
          "اقرأ ملاحظاتي", "روتيناتي", "ملخص الصباح", "جهات الاتصال", "مساعدة", "ارفع الصوت", "اخفض الصوت", "اكتم الصوت", "ارفع السطوع",
          "اخفض السطوع", "أوقف الفيديو", "شغل الفيديو", "المقطع التالي", "المقطع السابق", "تبويب جديد", "حدث الصفحة", "الصفحة السابقة",
          "ملء الشاشة", "كبر النافذة", "صغر كل النوافذ", "حدد الكل", "لخص الصفحة", "اقرأ هذه الصفحة", "اسكت", "أين أنا",
          "التقط صورة للشاشة", "درب صوتي", "ابدأ الإملاء", "افتح ايميلاتي", "الايميلات الجديدة", "افتح يوتيوب", "افتح ويكيبيديا",
          "افتح المفكرة", "افتح الحاسبة", "افتح الآلة الحاسبة", "افتح تقويم جوجل")


def _nearest(text: str) -> str | None:
    """A short command that sounds almost like this: 'روتي نتي' -> 'روتيناتي'. None when two are about as close."""
    def bare(t):
        return re.sub(r"[\W_]", "", fold(t))

    said = bare(text)
    if not 4 <= len(said) <= 20:
        return None
    score = sorted(((difflib.SequenceMatcher(None, said, bare(t)).ratio(), t) for t in _SHORT), reverse=True)
    best = score[0]
    rival = next((n for n, t in score[1:] if [x.label for x in _plan(t, 0) or []] != [x.label for x in _plan(best[1], 0) or []]), 0)
    return best[1] if best[0] >= 0.8 and best[0] - rival >= 0.06 else None


def plan(text: str, depth: int = 0) -> list[Step] | None:
    """The steps for a request; when it is not understood, try again in other wordings."""
    if not depth:  # "اكتبلي بالوورد تقرير": write in Word, not where the cursor is
        text = re.sub(r"^(?:اكتب|اكتبلي|كتبلي|اكتب لي)\s+(?:ب|في\s*|على\s+)ال?(?:وورد|ورد)\s+(?=\S)", "افتح وورد واكتب ",
                      clean(text))
    steps = _plan(text, depth)
    if steps is None and not depth:
        raw = clean(text)
        tried = {raw}
        for other in (_mend(raw), dialect(raw), dialect(_mend(raw)), _mend(dialect(raw))):
            if other and other not in tried:
                tried.add(other)
                steps = _plan(other, depth)
                if steps:
                    break
        near = None if steps else _nearest(raw)
        if near:
            steps = _plan(near, depth) or _plan(dialect(near), depth)
    return steps


def _plan(text: str, depth: int) -> list[Step] | None:
    raw = clean(text)
    s = fold(raw)
    m = re.match(rf"(?:{_POLITE}[\s،,]*)+", s)
    raw = raw[m.end():] if m else raw
    m = re.search(rf"[\s،,]+{_POLITE}[.!]?$", fold(raw))
    raw = raw[:m.start()] if m else raw

    from . import daily, desk, office, talk

    ready = daily.whole_plan(raw, depth)
    if ready:
        return ready
    whole_text = re.compile(f"(?:{_TYPE}|{_FIND}|{_REMIND}|{_NOTE})" + r"[\s:]|" + "|".join(office.FREE + daily.FREE + desk.FREE + talk.FREE))
    steps, kinds, kind = [], [], ""
    while raw:
        s = fold(raw)
        cut = None if whole_text.match(s) else _SPLIT.search(s)  # free text runs to the end
        part, raw = (raw[:cut.start()], raw[cut.end():]) if cut else (raw, "")
        if not part.strip():
            continue
        got = _clause(part.strip(), kind == "calc")
        if got is None:
            return None
        step, kind = got
        steps.append(step)
        kinds.append(kind)
    for step, after in zip(steps, kinds[1:] + [""]):  # only typing and keys need the right window in front
        step.last = after not in ("type", "key", "sum", "media", "mail", "page")
    return steps or None
