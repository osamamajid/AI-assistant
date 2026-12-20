"""WhatsApp messages, and dictation into any program."""
from __future__ import annotations

import difflib
import re
import time
import urllib.parse

from . import desk, extras, focus, office
from . import quick as q

A = q._any
_END = r"(?!\w)"

# ---- whatsapp --------------------------------------------------------
_WA = A("واتساب", "الواتساب", "واتس اب", "الواتس اب", "واتس", "الواتس", "whatsapp")
_WRITE = A("اكتب", "اكتب لي", "أرسل", "ابعث", "دز", "write", "send")
_MESSAGE = A("رسالة", "الرسالة", "مسج", "a message", "message")
_WA_FIRST = re.compile(rf"{_WRITE}\s+(?:{_MESSAGE}\s+)?(?:{A('في', 'على', 'ب', 'in', 'on')}\s*)?{_WA}\s+(?=\S)")
_WA_LATER = re.compile(rf"{_WRITE}\s+(?:{_MESSAGE}\s+)?([^:]{{1,60}}?)\s+(?:{_MESSAGE}\s+)?{A('في', 'على', 'ب', 'in', 'on')}\s*{_WA}{_END}\s*[:،,.]?\s*")
_SAYING = re.compile(rf"\s*[:،,]\s*|\s+(?:{A('نصها', 'نصه', 'قل له', 'قل لها', 'كله', 'كلها', 'تقول', 'يقول', 'saying')}){_END}\s*:?\s*")
_SEND_IT = re.compile(A("أرسل الرسالة", "أرسل رسالة الواتساب", "أرسل الواتساب", "ابعث الرسالة", "دز الرسالة", "send the message"))
_SAVE_NUMBER = re.compile(rf"{A('احفظ', 'سجل', 'أضف', 'save')}\s+{A('رقم', 'تلفون', 'موبايل', 'هاتف', 'number')}\s+(?=\S)")
_PHONE = re.compile(r"\+?[\d٠-٩][\d٠-٩\s().-]{6,20}[\d٠-٩]")


def phone(text: str) -> str | None:
    """A phone number in international digits; a local Iraqi mobile (07..) gets its country code."""
    digits = re.sub(r"[^\d+]", "", text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    if digits.startswith("+"):
        digits = digits[1:]
    elif digits.startswith("00"):
        digits = digits[2:]
    elif re.fullmatch(r"07\d{9}", digits):
        digits = "964" + digits[1:]
    elif digits.startswith("0"):
        return None  # another country's local form: the code is not known
    return digits if re.fullmatch(r"[1-9]\d{9,14}", digits) else None


def numbers() -> dict:
    return extras._load("phones.json", {})


def save_number(name: str, number: str) -> str:
    book = numbers()
    book[q._bare(name)] = {"name": name, "phone": number}
    extras._save("phones.json", book)
    return f"حفظت رقم {name}: +{number}"


def _person(text: str) -> tuple[str, str]:
    """'لأحمد' -> (name, number); the number is '' when it is not saved."""
    text = text.strip(" .،,:")
    hit = _PHONE.search(text)
    if hit and phone(hit.group()):
        return hit.group().strip(), phone(hit.group())
    m = re.match(rf"{A('إلى', 'to')}\s+|لل|ل\s*", q.fold(text))
    name, book = text[m.end():].strip() if m else text, numbers()
    for key in (q._bare(name), q._bare(text)):
        near = difflib.get_close_matches(key, book, 1, 0.85)
        if near:
            return book[near[0]]["name"], book[near[0]]["phone"]
    return name, ""


def _whatsapp_step(to: str, text: str) -> q.Step:
    name, number = _person(to)
    if not text:
        return office._say("رسالة واتساب", f"ماذا أكتب؟ مثال: اكتب ل{name or 'أحمد'} في واتساب: سأتأخر")

    def run(_screen):
        query = urllib.parse.urlencode({**({"phone": number} if number else {}), "text": text}, quote_via=urllib.parse.quote)
        app = any("whatsapp" in n for n in q.installed())
        link = ("whatsapp://send?" if app else "https://web.whatsapp.com/send?") + query
        if app:
            try:
                q._open_and_wait(link, "WhatsApp")
            except TimeoutError:
                pass
        else:
            q._show(link)
        pick = "" if number else (f" رقم {name} غير محفوظ عندي، فاختره أنت من القائمة. لحفظه قل: احفظ رقم {name} ثم الرقم.")
        return f"جهزت الرسالة ولم أرسلها.{pick} راجعها ثم قل: أرسل الرسالة."

    return q.Step(f"تجهيز رسالة واتساب إلى {name or 'شخص تختاره أنت'}: {text[:60]}", run, "compose")


def _send_message(screen) -> str:
    title = focus.current()[1]
    if "whatsapp" not in title.lower():
        return "لم أرسل شيئًا: نافذة واتساب ليست في المقدمة. انقر داخل مربع الرسالة ثم كرر الأمر."
    screen.key("enter")
    return "ضغطت إرسال. تأكد من ظهور الرسالة في المحادثة."


# ---- dictation -------------------------------------------------------
_DICTATE = re.compile(rf"(?:{A('ابدأ', 'ابداع', 'ابدأت', 'اكتب', 'شغل', 'افتح', 'start')}\s+)?{A('الإملاء', 'إملاء', 'إملاء طويل', 'اكتب ما أقول', 'اكتب ما اقوله', 'اكتب كلامي', 'اكتب اللي اكوله', 'اكتب الي اكوله', 'dictation')}"
                      rf"(?:\s+{A('في', 'على', 'ب', 'in')}\s*({A('وورد', 'الوورد', 'word')}))?")
_FINISH = re.compile(rf"(?:^|\s)(?:{A('انتهى الإملاء', 'أوقف الإملاء', 'انهي الإملاء', 'إنهاء الإملاء', 'نهاية الإملاء', 'توقف عن الكتابة', 'توقف عن كتابة', 'خلص الإملاء', 'stop dictation')})$")
_MARKS = [(re.compile(rf"\s*(?<!\w)(?:{A(*said)}){_END}[.،,]?"), mark) for said, mark in (
    (("سطر جديد", "فقرة جديدة", "new line"), "\n"), (("علامة استفهام", "question mark"), "؟"), (("علامة تعجب",), "!"),
    (("نقطتان", "نقطتين"), ":"), (("فاصلة", "comma"), "،"), (("ضع نقطة", "نقطة", "full stop"), "."))]


def _finish(heard: str) -> int | None:
    """Where the words that end dictation start. The recognizer often returns the last one as الإملام or الإملاع."""
    plain = q.fold(heard).rstrip(" .!؟?،")
    if m := _FINISH.search(plain):
        return m.start()
    near = lambda a, b, least: difflib.SequenceMatcher(None, a, q.fold(b)).ratio() >= least
    if (m := re.search(r"(?:^|\s)(\w+)\s+(\w+)$", plain)) and near(m[2], "الإملاء", 0.7) and any(
            near(m[1], verb, 0.75) for verb in ("انتهى", "أوقف", "إنهاء", "نهاية", "خلص")):
        return m.start()
    return None


# The app puts its own versions of these here
def listening(on: bool) -> None:
    pass


def stopped() -> bool:
    return False


def punctuate(text: str) -> str:
    """'مرحبا فاصلة كيف حالك علامة استفهام' -> 'مرحبا، كيف حالك؟'"""
    for pattern, mark in _MARKS:
        while m := pattern.search(q.fold(text)):
            before = text[:m.start()]
            text = (before.rstrip(" .،,؟!") if mark != "\n" else before) + mark + text[m.end():]
    return re.sub(r"\n ", "\n", re.sub(r" {2,}", " ", text))


def _dictate(screen, new_word: bool) -> str:
    from . import voice

    if voice.backend() != "whisper":
        return "الإملاء يحتاج مكتبة الصوت: pip install -r requirements-voice.txt"
    if new_word:
        try:
            before = set(focus.windows())
            desk._create("docx", "إملاء", extras.folder("Desktop"), "")
            end = time.time() + 40
            while time.time() < end and not ({*focus.windows()} - before and "إملاء" in focus.current()[1]):
                time.sleep(0.3)
            time.sleep(1)
        except OSError as e:
            return f"لم أستطع إنشاء مستند Word: {e}"
    hwnd, title = focus.current()
    if focus.WIN and (not hwnd or focus.is_ours(hwnd)):
        return "لا أعرف أين أكتب. انقر داخل المكان المطلوب أولًا ثم كرر الأمر."
    words, finished = 0, False
    listening(True)
    try:
        for heard in voice.dictation(stopped):
            end = _finish(heard)
            if end is not None:
                heard, finished = heard[:end], True
            text = punctuate(heard).strip(" ")
            if text.strip():
                if focus.WIN and focus.current()[0] != hwnd:
                    return f"توقفت لأن نافذة أخرى صارت في المقدمة، وكتبت قبلها {words} كلمة. آخر ما سمعته ولم أكتبه: {text}"
                parts = text.split("\n")
                for i, part in enumerate(parts):
                    if i:
                        # Shift+Enter starts a line without sending, in chats as well as in documents
                        screen.key("shift+enter")
                    if part:
                        screen.type_text(part + ("" if i < len(parts) - 1 else " "))
                words += len(text.split())
            if finished:
                break
    finally:
        listening(False)
    return f"انتهى الإملاء: كتبت {words} كلمة. راجعها، فقد أخطئ في بعض الكلمات." if words else "لم أسمع كلامًا لأكتبه."


# ---- one request -----------------------------------------------------
FREE = [rf"{_WRITE}\s.*{_WA}{_END}", _SAVE_NUMBER.pattern]


def parse(raw: str) -> tuple[q.Step, str] | None:
    s = q.fold(raw)
    whole = s.rstrip(" .!؟?،")
    if _SEND_IT.fullmatch(whole):
        return q.Step("إرسال رسالة واتساب المفتوحة أمامك", _send_message, "send_message"), "mail"
    m = _SAVE_NUMBER.match(s)
    if m:
        hit = _PHONE.search(raw, m.end())
        name = raw[m.end():hit.start()].strip(" :،,") if hit else ""
        number = phone(hit.group()) if hit else None
        if not name or not number:
            return office._say("حفظ رقم", "اكتب الاسم ثم الرقم مع رمز الدولة، مثل: احفظ رقم أحمد +9647701234567"), "say"
        return q.Step(f"حفظ رقم {name}: +{number}", lambda _s: save_number(name, number), "contact"), "say"
    m = _DICTATE.fullmatch(whole)
    if m:
        word = bool(m.group(1))
        return q.Step("الإملاء: تكلم، وللإنهاء قل «انتهى الإملاء»", lambda sc: _dictate(sc, word), "type", {"text": ""}), "type"
    m = _WA_FIRST.match(s)
    if m:
        rest = raw[m.end():]
        cut = _SAYING.search(q.fold(rest))
        to, text = (rest[:cut.start()], rest[cut.end():]) if cut else (rest.split(" ", 1) + [""])[:2]
        return _whatsapp_step(to, text.strip()), "mail"
    m = _WA_LATER.match(s)
    if m:
        text = raw[m.end():]
        cut = re.match(_SAYING.pattern, q.fold(" " + text))
        return _whatsapp_step(raw[m.start(1):m.end(1)], (text[cut.end() - 1:] if cut and cut.end() > 1 else text).strip()), "mail"
    return None
