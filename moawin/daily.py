"""Reading the open page aloud, music and video, one-command routines, and the morning summary."""
from __future__ import annotations

import collections
import datetime
import re
import subprocess
import time

from . import extras, focus, office, secret, speech
from . import quick as q

A = q._any

# ---- the text of the open window -------------------------------------
# Windows' accessibility interface gives the text without touching the mouse, keyboard or clipboard.
_UIA = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$A=[System.Windows.Automation.AutomationElement]
$T=[System.Windows.Automation.TextPattern]::Pattern
$w=$A::FromHandle([IntPtr]HWND)
$c=New-Object System.Windows.Automation.PropertyCondition($A::IsTextPatternAvailableProperty,$true)
$best='';$picked=''
foreach($try in 1..6){
  foreach($e in $w.FindAll([System.Windows.Automation.TreeScope]::Subtree,$c)){
    try{
      if($e.Current.IsOffscreen){continue}
      $k=$e.Current.ControlType.ProgrammaticName
      if($k -notin 'ControlType.Document','ControlType.Edit'){continue}
      $p=$e.GetCurrentPattern($T)
      foreach($r in $p.GetSelection()){$x=$r.GetText(8000);if($x.Trim().Length -gt $picked.Length){$picked=$x.Trim()}}
      $x=$p.DocumentRange.GetText(20000)
      if($k -eq 'ControlType.Edit' -and $x.Length -lt 200){continue}
      if($x.Length -gt $best.Length){$best=$x}
    }catch{}
  }
  if($best.Trim().Length -gt 40 -or $picked.Length -gt 20){break}
  Start-Sleep -Milliseconds 700
}
if($picked.Length -gt 20){$picked}else{$best}
"""


def window_text(hwnd: int) -> str:
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", _UIA.replace("HWND", str(int(hwnd)))],
                       capture_output=True, timeout=60, creationflags=0x08000000)
    return r.stdout.decode("utf-8", "ignore").replace("\r", "\n").replace("\ufffc", " ").strip()


def copied_text(screen, hwnd: int) -> str:
    """Browsers often hide the page from the accessibility interface: copy it, then put the clipboard back."""
    import pyperclip

    old, text = pyperclip.paste(), ""
    try:
        for keys in (("ctrl+c",), ("ctrl+a", "ctrl+c")):  # what is selected, else the whole page
            pyperclip.copy("")
            for k in keys:
                if focus.current()[0] != hwnd:
                    return ""
                screen.key(k)
                time.sleep(0.2)
            end = time.time() + 2
            while time.time() < end and not text:
                time.sleep(0.1)
                text = pyperclip.paste()
            if len(text.strip()) > 20:
                break
            text = ""
        if len(keys) == 2 and focus.current()[0] == hwnd:
            screen.key("right")  # in a text box, drop the selection so typing cannot replace it
    finally:
        pyperclip.copy(old)
    return text.replace("\r", "")


def main_text(text: str) -> str:
    """Leave out menus and buttons: keep the lines that read like sentences."""
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
    keep = [x for x in lines if len(x.split()) >= 6 or (len(x.split()) >= 3 and x[-1] in ".!؟?:،")]
    return "\n".join(keep) if sum(map(len, keep)) >= 120 else "\n".join(x for x in lines if x)


def key_sentences(text: str, count: int = 5) -> list[str]:
    """The sentences that carry the text's most frequent words, in their original order."""
    parts = [p.strip() for p in re.split(r"(?<=[.!؟?])\s+|\n+", text) if len(p.split()) >= 4]
    parts = list(dict.fromkeys(parts))
    count = min(count, max(2, round(len(parts) * 0.4)))
    if len(parts) <= count:
        return parts
    words = [[w for w in re.findall(r"\w+", q._bare(p)) if len(w) > 3] for p in parts]
    freq = collections.Counter(w for ws in words for w in set(ws))
    score = [sum(freq[w] - 1 for w in set(ws)) / (len(ws) + 6) for ws in words]
    best = sorted(range(len(parts)), key=lambda i: (-score[i], i))[:count]
    return [parts[i] for i in sorted(best)]


def _read(screen, summarize: bool) -> str:
    hwnd, title = focus.current()
    if not focus.WIN or not hwnd or focus.is_ours(hwnd):
        return "لا أرى صفحة مفتوحة. انقر على الصفحة المطلوبة أولًا ثم كرر الأمر."
    text = window_text(hwnd)
    if len(text) < 200 and q._BROWSERS.search(title):
        text = copied_text(screen, hwnd) or text
    text = main_text(text)
    if len(text) < 20:
        return f"لم أستطع قراءة نص من هذه النافذة ({title[:60]})."
    if summarize:
        text = "أهم الجمل في الصفحة:\n" + "\n".join("- " + s[:300] for s in key_sentences(text))
    elif len(text) > 3000:
        text = text[:3000].rsplit(" ", 1)[0] + " …\nهذا أول الصفحة. حدد جزءًا منها ثم كرر الأمر لأقرأه."
    if not speech.auto:
        speech.say(text)
    return text


_PAGE = A("هذه الصفحة", "الصفحة", "الشاشة", "النص", "النص المحدد", "الايميل", "الإيميل المفتوح", "الايميل المفتوح", "المقال",
          "المستند", "this page", "the page", "this email")
_READ = re.compile(rf"(?:{A('اقرأ', 'اقرألي', 'اقرأ لي', 'اقرا لي', 'read')})\s+{_PAGE}")
_SUM = re.compile(rf"(?:{A('لخص', 'لخصلي', 'لخص لي', 'تلخيص', 'ملخص', 'summarize')})\s+{_PAGE}")
_HUSH = re.compile(A("اسكت", "توقف عن الكلام", "توقف عن القراءة", "كافي", "stop talking"))
_ADD_VOICE = re.compile(A("أضف صوت عربي", "أضف صوتا عربيا", "ثبت صوت عربي", "add arabic voice"))
_FORGET = re.compile(A("احذف مفتاح كلود", "احذف مفتاح claude", "forget the claude key"))

# ---- music and video -------------------------------------------------
_FORWARD = A("قدم", "قدم الفيديو", "تقديم", "قدم الى الامام", "forward")
_BACK = A("رجع", "رجع الفيديو", "أرجع الفيديو", "ترجيع", "rewind")
_LEVEL = re.compile(rf"(?:{A('اجعل الصوت', 'خلي الصوت', 'اضبط الصوت على', 'الصوت على', 'الصوت', 'set volume to', 'volume')})\s+(\d{{1,3}})\s*%?")


def _seek(seconds: int):
    def run(screen):
        hwnd, title = focus.current()
        if "YouTube" not in title:
            hwnd = next((h for h, t in focus.windows().items() if "YouTube" in t), 0)
            if not hwnd or not focus.bring_front(hwnd):
                return "التقديم والترجيع يعملان في يوتيوب. افتح الفيديو أولًا."
        screen.key("l" if seconds > 0 else "j", max(1, round(abs(seconds) / 10)))  # YouTube's own 10-second keys

    return run


def _media(whole: str) -> q.Step | None:
    for pattern, sign, label in ((_FORWARD, 1, "تقديم"), (_BACK, -1, "ترجيع")):
        m = re.match(pattern + r"(?!\w)\s*", whole)
        if m:
            rest = whole[m.end():]
            got = (10, len(rest)) if not rest else q.duration(rest)
            if got and got[1] == len(rest) and got[0] <= 1000:
                return q.Step(f"{label} {got[0]} ثانية", _seek(sign * got[0]), "key", {"text": "l"})
    m = _LEVEL.fullmatch(whole)
    if m and int(m.group(1)) <= 100:
        n = int(m.group(1))

        def run(screen):
            screen.key("volumedown", 50)  # each press is 2%
            if n >= 2:
                screen.key("volumeup", round(n / 2))

        return q.Step(f"ضبط الصوت على {n}%", run, "key", {"text": "volumeup"})
    return None


# ---- routines --------------------------------------------------------
DEFAULTS = {"وضع العمل": "افتح ايميلاتي ثم افتح كروم ثم افتح مجلد المستندات",
            "وضع الراحة": "صغر كل النوافذ ثم افتح يوتيوب"}
_NEW_ROUTINE = re.compile(rf"(?:{A('أنشئ', 'اعمل', 'أضف', 'سوي', 'سجل', 'عدل', 'create')})\s+{A('روتين', 'روتينا', 'routine')}\s+([^:]+?)\s*:\s*(?=\S)")
_DEL_ROUTINE = re.compile(rf"{A('احذف', 'الغ', 'الغي', 'delete')}\s+{A('روتين', 'routine')}\s+(?=\S)")
_LIST_ROUTINES = re.compile(A("روتيناتي", "الروتينات", "اعرض الروتينات", "my routines"))
_RUN = re.compile(rf"(?:(?:{A('شغل', 'ابدأ', 'فعل', 'نفذ', 'run', 'start')})\s+)?(?:{A('روتين', 'routine')}\s+)?(?=\S)")
_BRIEF = re.compile(A("ملخص الصباح", "صباح الخير", "ملخص اليوم", "ملخص يومي", "شنو عندي اليوم", "ماذا عندي اليوم", "good morning"))


def routines() -> dict:
    """Comparable name -> {'name', 'text'}; a deleted built-in one is stored as None."""
    book = {q._bare(n): {"name": n, "text": t} for n, t in DEFAULTS.items()}
    book.update(extras._load("routines.json", {}))
    return {k: v for k, v in book.items() if v}


def _store_routine(name: str, text: str | None) -> None:
    book = extras._load("routines.json", {})
    book[q._bare(name)] = {"name": name, "text": text} if text else None
    extras._save("routines.json", book)


def _new_routine(name: str, text: str) -> str:
    _store_routine(name, text)
    return f"حفظت روتين «{name}». قل «{name}» لتشغيله."


def brief() -> str:
    now = datetime.datetime.now()
    tonight = now.replace(hour=23, minute=59, second=59).timestamp()
    due = [r for r in extras._load("reminders.json", []) if r["due"] <= tonight and not r.get("appt")]
    appts = [a for a in office.appointments() if a["at"] <= tonight]
    hello = "صباح الخير" if now.hour < 12 else "مساء الخير"
    lines = [f"{hello}. اليوم {office.day_and_clock(now.timestamp())}."]
    lines.append("مواعيدك اليوم: " + "، ".join(f"{a['title']} الساعة {extras.clock(a['at'])}" for a in appts) + "."
                 if appts else "لا توجد مواعيد اليوم.")
    for title, items in (("المتابعات", [r for r in due if r.get("follow")]),
                         ("التذكيرات", [r for r in due if not r.get("follow")])):
        if items:
            lines.append(f"{title}: " + "، ".join(f"{r['text']} الساعة {extras.clock(r['due'])}" for r in items) + ".")
    if not appts:
        later = office.appointments()
        if later:
            lines.append(f"أقرب موعد: {later[0]['title']}، {office.day_and_clock(later[0]['at'])}.")
    lines.append("أفتح لك الآن إيميلات آخر يوم غير المقروءة.")
    return "\n".join(lines)


def whole_plan(raw: str, depth: int) -> list[q.Step] | None:
    """Requests that are several steps at once: a routine's name, or the morning summary."""
    whole = q.fold(raw).rstrip(" .!؟?،")
    if _BRIEF.fullmatch(whole):
        mail = office.GMAIL + "#search/is%3Aunread+newer_than%3A1d"
        return [q.Step("ملخص اليوم", lambda _s: brief(), "wait"),
                q.Step("فتح الإيميلات الجديدة", lambda _s: q._show(mail))]
    if depth:
        return None
    r = routines().get(q._bare(whole[_RUN.match(whole).end():])) if whole else None
    return q.plan(r["text"], depth + 1) if r else None


FREE = [_NEW_ROUTINE.pattern]


def parse(raw: str) -> tuple[q.Step, str] | None:
    s = q.fold(raw)
    whole = s.rstrip(" .!؟?،")
    for pattern, short in ((_READ, False), (_SUM, True)):
        if pattern.fullmatch(whole):
            step = q.Step("استخراج أهم ما في الصفحة" if short else "قراءة الصفحة", lambda s: _read(s, short), "wait")
            step.smart = short  # a real summary needs a capable model
            return step, "page"
    if _HUSH.fullmatch(whole):
        return q.Step("إيقاف الكلام", lambda _s: speech.stop(), "wait"), "say"
    if _ADD_VOICE.fullmatch(whole):
        return q.Step("فتح إعدادات الأصوات في ويندوز", lambda _s: q._open("ms-settings:speech")), "app"
    if _FORGET.fullmatch(whole):
        return q.Step("حذف مفتاح Claude", lambda _s: secret.forget(), "wait"), "say"
    if _LIST_ROUTINES.fullmatch(whole):
        return q.Step("الروتينات", lambda _s: "\n".join(f"{r['name']}: {r['text']}" for r in routines().values())
                      or "لا توجد روتينات.", "wait"), "say"
    m = _NEW_ROUTINE.match(s)
    if m:
        name, text = raw[m.start(1):m.end(1)].strip(), raw[m.end():]
        if q.plan(name, 1):
            return office._say("حفظ روتين", f"«{name}» أمر موجود. اختر اسمًا آخر للروتين."), "say"
        if not q.plan(text, 1):
            return office._say("حفظ روتين", "لم أفهم كل خطوات الروتين. استعمل أوامر فورية بينها «ثم»، مثل: "
                                            "أنشئ روتين وضع الدراسة: افتح يوتيوب ثم افتح المفكرة"), "say"
        return q.Step(f"حفظ روتين {name}", lambda _s: _new_routine(name, text), "routine"), "say"
    m = _DEL_ROUTINE.match(s)
    if m:
        name = raw[m.end():len(whole)]
        known = q._bare(name) in routines()
        return q.Step(f"حذف روتين {name}", lambda _s: (_store_routine(name, None), f"حذفت روتين {name}.")[1] if known
                      else f"لا يوجد روتين باسم {name}.", "routine"), "say"
    step = _media(whole)
    return (step, "media") if step else None
