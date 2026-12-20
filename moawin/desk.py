"""Folders, new files, Office and Google documents, notifications and location for the instant commands."""
from __future__ import annotations

import difflib
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

from . import extras, newfile, office
from . import quick as q

A = q._any
_END = r"(?!\w)"

# ---- folders ---------------------------------------------------------
_FOLDER = A("مجلد", "المجلد", "مجلدا", "فولدر", "الفولدر", "folder", "the folder")
_OPEN_FOLDER = re.compile(rf"{q._OPEN}\s+{_FOLDER}\s+(?=\S)")
_DRIVE = re.compile(rf"(?:{q._OPEN}\s+)?{A('القرص', 'قرص', 'البارتشن', 'الدرايف', 'درايف', 'drive')}\s+"
                    rf"([a-z]|{A('سي', 'دي', 'اي', 'اف')})(?:\s*:)?")
_LETTERS = {q.fold(k): v for k, v in {"سي": "c", "دي": "d", "اي": "e", "اف": "f"}.items()}
_CODE_NAMES = A("فيجوال ستوديو كود", "فيجوال ستوديو", "في اس كود", "الفيجوال", "vs code", "vscode", "visual studio code",
                "vs cod", "vocode")
_IN_CODE = re.compile(rf"{q._OPEN}\s+(?:{_FOLDER}|{A('مشروع', 'المشروع', 'project')})\s+(.+?)\s+"
                      rf"{A('في', 'على', 'ب', 'in', 'with')}\s*{_CODE_NAMES}")


def find_folders(name: str, limit: float = 6) -> list[Path]:
    """Folders in the user's own places with this name; when none has exactly it, those containing it."""
    key, end, exact, near = q._bare(name), time.time() + limit, {}, {}
    for place in extras._FOLDER_KEYS:
        for root, dirs, _ in os.walk(extras.folder(place)):
            dirs[:] = [d for d in dirs if d.lower() not in extras._SKIP and not d.startswith(".")]
            for d in dirs:
                low = q._bare(d)
                if key == low:
                    exact[Path(root) / d] = None
                elif key in low:
                    near[Path(root) / d] = None
            if time.time() > end:
                break
    return sorted(exact or near, key=lambda p: len(p.parts))


def _code() -> str | None:
    """VS Code's program file."""
    for base in (os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("PROGRAMFILES", "")):
        exe = Path(base) / "Microsoft VS Code" / "Code.exe"
        if exe.is_file():
            return str(exe)
    found = shutil.which("code")
    return found if found and not found.lower().endswith((".cmd", ".bat")) else None


def _known_folder(name: str) -> Path | None:
    near = difflib.get_close_matches(q._bare(name), q._FOLDERS, 1, 0.75)
    place = q._FOLDERS[near[0]] if near else None
    return extras.folder(place) if place else None


def _open_folder(name: str, code: bool = False) -> str:
    known = _known_folder(name)
    hits = [known] if known else find_folders(name)
    if not hits:
        return f"لم أجد مجلدًا باسم «{name}» في سطح المكتب والتنزيلات والمستندات والصور والموسيقى والفيديو."
    if len(hits) > 1 and (code or q._bare(hits[0].name) != q._bare(name)):
        return "وجدت أكثر من مجلد:\n" + "\n".join(str(p) for p in hits[:5])
    if code:
        exe = _code()
        if not exe:
            return "برنامج VS Code غير مثبت على هذا الجهاز."
        subprocess.Popen([exe, str(hits[0])])
        return f"فتحت {hits[0]} في VS Code."
    try:
        q._open_and_wait(str(hits[0]), hits[0].name, "folder")
    except TimeoutError:
        pass
    more = f" ويوجد {len(hits) - 1} غيره بالاسم نفسه." if len(hits) > 1 else ""
    return f"فتحت {hits[0]}.{more}"


# ---- new files and folders -------------------------------------------
_MAKE = A("أنشئ", "أنشئ لي", "أنشأ", "انشاء", "إنشاء", "اعمل", "اعمل لي", "اعملي", "سوي", "سوي لي", "سويلي", "أضف", "جهز",
          "create", "create a", "make", "make a", "new")
_GOOGLE = A("جوجل", "قوقل", "كوكل", "غوغل", "google")
_KINDS = (  # most specific first
    ("folder", _FOLDER),
    ("gdoc", rf"(?:{A('ملف', 'مستند')}\s+)?(?:{_GOOGLE}\s+{A('دوكس', 'دوكيومنت', 'docs', 'doc', 'word')}|"
             rf"{A('مستند', 'وورد', 'ملف')}\s+{_GOOGLE})"),
    ("gsheet", rf"(?:{A('ملف', 'جدول')}\s+)?(?:{_GOOGLE}\s+{A('شيت', 'شيتس', 'sheets', 'sheet', 'excel')}|"
               rf"{A('جدول', 'اكسل')}\s+{_GOOGLE})"),
    ("gslides", rf"(?:{A('ملف', 'عرض')}\s+)?(?:{_GOOGLE}\s+{A('سلايدز', 'سلايد', 'slides', 'ppt')}|"
                rf"{A('عرض تقديمي', 'عرض', 'بوربوينت', 'باوربوينت')}\s+{_GOOGLE})"),
    ("docx", rf"(?:{A('ملف', 'مستند', 'الملف')}\s+)?{A('وورد', 'الوورد', 'ورد', 'word', 'word file', 'word document')}|"
             rf"{A('مستند', 'مستندا', 'document')}"),
    ("xlsx", rf"(?:{A('ملف', 'جدول', 'مصنف', 'شيت')}\s+)?{A('اكسل', 'الاكسل', 'اكسيل', 'excel', 'excel file', 'excel sheet')}|"
             rf"{A('جدول', 'جدولا')}"),
    ("pptx", rf"(?:{A('ملف', 'عرض')}\s+)?{A('بوربوينت', 'باوربوينت', 'باور بوينت', 'powerpoint', 'ppt', 'powerpoint file')}|"
             rf"{A('عرض تقديمي', 'عرضا تقديميا', 'عرض تقديم', 'عرض التقديم', 'العرض التقديمي', 'presentation')}"),
    ("txt", A("ملف نصي", "ملفا نصيا", "ملف نص", "ملف", "ملفا", "text file", "file")),
)
_KINDS = tuple((kind, re.compile(rf"(?:{pattern}){_END}")) for kind, pattern in _KINDS)
_MAKE_IT = re.compile(rf"{_MAKE}\s+(?=\S)")
_NAMED = re.compile(rf"\s*(?:{A('جديد', 'جديدا', 'new')}{_END}\s*)?"
                    rf"(?:{A('اسمه', 'اسمها', 'باسم', 'سمه', 'سميه', 'بعنوان', 'عنوانه', 'named', 'called')}{_END}\s*:?\s*)?")
_TEXT = re.compile(rf"(?:^|\s+)و?\s?{A('اكتب فيه', 'اكتب بيه', 'اكتب داخله', 'اكتب', 'نصه', 'محتواه', 'فيه', 'with the text')}"
                   rf"{_END}\s*:?\s*")
_PLACE = re.compile(rf"(?:^|\s+){A('في', 'على', 'داخل', 'in', 'on')}\s+(?:{_FOLDER}\s+)?(?=\S)")
_GDOCS = {"gdoc": ("مستند جوجل", "document"), "gsheet": ("جدول جوجل", "spreadsheets"), "gslides": ("عرض جوجل", "presentation")}
_FILES = {"docx": ("مستند Word", "مستند جديد", newfile.word), "xlsx": ("جدول Excel", "جدول جديد", newfile.excel),
          "pptx": ("عرض PowerPoint", "عرض جديد", newfile.powerpoint), "txt": ("ملف نصي", "ملف جديد", None)}
_OPEN_AND_WRITE = re.compile(rf"{q._OPEN}\s+(?:{A('برنامج', 'ملف')}\s+)?"
                             rf"({A('وورد', 'الوورد', 'ورد', 'word', 'اكسل', 'الاكسل', 'excel', 'بوربوينت', 'باوربوينت', 'powerpoint')})"
                             rf"\s+(?:ثم\s+)?و?\s?{A('اكتب فيه', 'اكتب', 'write')}\s+(?=\S)")


def safe_name(name: str) -> str:
    """A name Windows accepts for a file or folder; it can never point to another place."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .،")[:80].strip(" .")
    return name + "_" if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name) else name


def _create(kind: str, name: str, where: Path, text: str) -> str:
    name = safe_name(name)
    where.mkdir(parents=True, exist_ok=True)
    if kind == "folder":
        path = where / (name or "مجلد جديد")
        if name and path.exists():
            return f"هذا الاسم موجود من قبل: {path}"
        path = extras._free_name(path)
        path.mkdir()
        return f"أنشأت المجلد {path}"
    label, default, write = _FILES[kind]
    name = re.sub(rf"(?i)\.{kind}$", "", name) or default
    plain = kind == "txt" and re.search(r"(?i)\.(txt|md|csv)$", name)
    path = extras._free_name(where / (name if plain else f"{name}.{kind}"))
    if write:
        write(path, text)
    else:
        path.write_text(text + "\n" if text else "", encoding="utf-8-sig")
    q._open(str(path))
    return f"أنشأت {path} وفتحته."


def _make_step(raw: str) -> q.Step | None:
    """What follows 'create': the kind, then a name, a place and a text, all optional."""
    s = q.fold(raw)
    kind, m = next(((k, m) for k, p in _KINDS if (m := p.match(s))), (None, None))
    if not kind:
        return None
    rest = raw[m.end():]
    rest = rest[_NAMED.match(q.fold(rest)).end():]
    text = ""
    m = _TEXT.search(q.fold(rest)) if kind != "folder" else None
    if m:
        rest, text = rest[:m.start()], rest[m.end():].strip()
    rest = rest.strip(" .!؟?،:")
    where = extras.folder("Desktop")
    places = list(_PLACE.finditer(q.fold(rest)))
    if places:
        place = places[-1]
        target, said_folder = rest[place.end():], re.search(_FOLDER, place.group())
        known = _known_folder(target)
        hits = [known] if known else find_folders(target) if said_folder else []
        if hits:
            where, rest = hits[0], rest[:place.start()]
        elif said_folder:
            return office._say("إنشاء", f"لم أجد مجلدًا باسم «{target}». أنشئه أولًا أو اختر مكانًا آخر.")
    name = rest.strip(" .،:")
    if kind in _GDOCS:
        label, part = _GDOCS[kind]

        def run(_screen):
            q._show(f"https://docs.google.com/{part}/create" + (f"?title={urllib.parse.quote(name)}" if name else ""))
            if not text:
                return f"فتحت {label} جديدًا. يُحفظ في حساب جوجل المفتوح في متصفحك."
            import pyperclip

            pyperclip.copy(text)
            return f"فتحت {label} جديدًا ونسخت النص لك. انقر داخله ثم قل: الصق."

        return q.Step(f"إنشاء {label} {name}".strip(), run)
    label = "مجلد" if kind == "folder" else _FILES[kind][0]
    return q.Step(f"إنشاء {label} {name} في {where.name}".replace("  ", " "),
                  lambda _s: _create(kind, name, where, text), "make_file")


# ---- notifications ---------------------------------------------------
_NOTIFY = re.compile(rf"(?:{A('أرسل لي', 'أرسل', 'ابعث', 'ابعث لي', 'اعرض', 'أظهر', 'send', 'send a', 'show a')}\s+)?"
                     rf"{A('إشعار', 'إشعارا', 'تنبيه', 'تنبيها', 'notification')}{_END}"
                     rf"\s*(?:{A('نصه', 'يقول', 'بأن', 'بعنوان', 'saying')}{_END})?\s*:?\s*")
_TOAST = r"""
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.Encoding]::UTF8
$id='Moawin.Assistant'; $k="HKCU:\Software\Classes\AppUserModelId\$id"
if(-not(Test-Path $k)){[void](New-Item $k -Force)}
Set-ItemProperty $k DisplayName (-join [char[]](0x0645,0x0639,0x0627,0x0648,0x0646))
[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText01)
[void]$x.GetElementsByTagName('text').Item(0).AppendChild($x.CreateTextNode([Console]::In.ReadToEnd()))
$n=[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id)
$n.Show([Windows.UI.Notifications.ToastNotification]::new($x)); [string]$n.Setting
"""


def _powershell(script: str, text: str = "", timeout: int = 30) -> tuple[int, str]:
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], input=text.encode("utf-8"), capture_output=True,
                       timeout=timeout, creationflags=extras._HIDE)
    return r.returncode, r.stdout.decode("utf-8", "replace").strip()


def toast(text: str) -> str:
    """A Windows notification. Returns 'Enabled' when Windows is allowed to show it."""
    if not extras.WIN:
        return ""
    try:
        return _powershell(_TOAST, text[:400])[1]
    except (OSError, subprocess.TimeoutExpired):
        return ""


def toast_soon(text: str) -> None:
    threading.Thread(target=toast, args=(text,), daemon=True).start()


def _notify_step(raw: str) -> q.Step:
    if not raw:
        return office._say("إشعار", "ماذا أكتب في الإشعار؟ مثال: أرسل إشعار الاجتماع بدأ")
    if re.match(rf"{q._AFTER}\s|{A('الساعة', 'غدا', 'باجر')}\s", q.fold(raw)):
        later = q._reminder(raw)
        if later:
            return later

    def run(_screen):
        if toast(raw) == "Enabled":
            return f"أرسلت الإشعار: {raw}"
        return "لم يظهر الإشعار، لأن إشعارات ويندوز متوقفة. شغّلها من الإعدادات ثم النظام ثم الإشعارات."

    return q.Step(f"إرسال إشعار على هذا الجهاز: {raw[:60]}", run, "notify")


# ---- location --------------------------------------------------------
_WHERE = re.compile(A("أين أنا", "أين أنا الآن", "أين موقعي", "وين أنا", "موقعي", "موقعي الحالي", "ما هو موقعي", "ما موقعي",
                      "حدد موقعي", "افتح موقعي", "اعرض موقعي", "my location", "where am i", "location", "اللوكيشن", "لوكيشن"))
_COPY_PLACE = re.compile(A("انسخ موقعي", "انسخ الموقع", "copy my location"))
_SEND_PLACE = re.compile(rf"{A('أرسل', 'ابعث', 'دز', 'شارك', 'send', 'share')}\s+{A('موقعي', 'اللوكيشن', 'لوكيشن', 'my location')}"
                         rf"\s+{A('إلى', 'ل', 'مع', 'to', 'with')}\s*(?=\S)")
_ROUTE = re.compile(rf"(?:{A('افتح', 'اعرض')}\s+)?{A('الطريق الى', 'الطريق ل', 'الاتجاهات الى', 'كيف اروح الى', 'كيف أذهب الى', 'شلون اروح الى', 'شلون اروح ل', 'directions to')}\s*(?=\S)")
_NEAR = re.compile(rf"(?:{A('ابحث عن', 'وين', 'أين')}\s+)?(?:{A('أقرب', 'nearest')}\s+(\S.*)|"
                   rf"(\S.*?)\s+{A('قريب مني', 'قريبة مني', 'القريبة مني', 'near me')})")
_GPS = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Devices.Geolocation.Geolocator,Windows.Devices.Geolocation,ContentType=WindowsRuntime]
$as=[System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'}|Select-Object -First 1
$g=New-Object Windows.Devices.Geolocation.Geolocator; $g.DesiredAccuracy='High'
$t=$as.MakeGenericMethod([Windows.Devices.Geolocation.Geoposition]).Invoke($null,@($g.GetGeopositionAsync()))
if(-not $t.Wait(25000)){exit 4}
$c=$t.Result.Coordinate; $i=[Globalization.CultureInfo]::InvariantCulture
$c.Point.Position.Latitude.ToString('F5',$i)+' '+$c.Point.Position.Longitude.ToString('F5',$i)+' '+$c.Accuracy.ToString('F0',$i)
"""
NO_PLACE = "لم أستطع معرفة الموقع. افتح إعدادات ويندوز ثم الخصوصية ثم الموقع، واسمح لتطبيقات سطح المكتب باستعماله."


def location() -> tuple[str, int] | None:
    """('lat,lon', accuracy in metres) from Windows, or None."""
    if not extras.WIN:
        return None
    try:
        code, out = _powershell(_GPS, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.fullmatch(r"(-?\d+\.\d+) (-?\d+\.\d+) (\d+)", out)
    return (f"{m.group(1)},{m.group(2)}", int(m.group(3))) if m and not code else None


def _map(place: str) -> str:
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(place, safe=",")


def _about(metres: int) -> str:
    return f"{metres} متر" if metres < 1000 else f"{metres / 1000:.0f} كم"


def _where(_screen) -> str:
    got = location()
    if not got:
        return NO_PLACE
    q._show(_map(got[0]))
    return f"فتحت موقعك على الخريطة. الدقة نحو {_about(got[1])}."


def _copy_place(_screen) -> str:
    got = location()
    if not got:
        return NO_PLACE
    import pyperclip

    pyperclip.copy(_map(got[0]))
    return f"نسخت رابط موقعك. الدقة نحو {_about(got[1])}. الصقه في أي محادثة."


def _send_place(to: str) -> q.Step:
    def run(screen):
        got = location()
        if not got:
            return NO_PLACE
        return office._mail_step(f"إلى {to} بعنوان موقعي نصه {_map(got[0])}").run(screen)

    return q.Step(f"تجهيز إيميل فيه موقعك إلى {to}", run, "compose")


# ---- google calendar -------------------------------------------------
_GCAL = A("تقويم جوجل", "تقويم قوقل", "تقويم كوكل", "جوجل كالندر", "كالندر", "google calendar", "التقويم")
_GCAL_OPEN = re.compile(rf"(?:{q._OPEN}\s+)?{_GCAL}|"
                        rf"{A('مواعيدي', 'ما هي مواعيدي', 'اعرض مواعيدي', 'شنو مواعيدي')}\s+{A('في', 'على', 'ب')}\s+{_GCAL}")
_GCAL_ADD = re.compile(rf"{A('أضف', 'سجل', 'ضع', 'احجز', 'add')}\s+(\S.*?)\s+{A('في', 'إلى', 'على', 'to', 'in')}\s+{_GCAL}"
                       r"(?:\s+(\S.*))?")


def _gcal_step(words: str) -> q.Step:
    try:
        got = office.when(words)
    except ValueError as e:
        return office._say("موعد في تقويم جوجل", str(e))
    if not got:
        return office._say("موعد في تقويم جوجل", "متى الموعد؟ مثال: أضف اجتماع غدا الساعة 5 في تقويم جوجل")
    at, title = got
    title = re.sub(rf"^{A('موعد', 'الموعد')}\s+(?=\S)", "", title) or "موعد"

    def run(_screen):
        q._show(office.calendar_url(at, title))
        return f"فتحت {title}، {office.day_and_clock(at)} في تقويم جوجل. راجعه واضغط حفظ."

    return q.Step(f"موعد في تقويم جوجل: {title}، {office.day_and_clock(at)}", run)


# ---- one request -----------------------------------------------------
_FILE_KINDS = "|".join(p.pattern for k, p in _KINDS if k != "folder")
FREE = [rf"{_MAKE}\s+(?:{_FILE_KINDS})(?:\s.*)?\sو?\s?{A('اكتب فيه', 'اكتب بيه', 'اكتب داخله', 'اكتب', 'نصه', 'محتواه')}\s",
        _OPEN_AND_WRITE.pattern, _NOTIFY.pattern + r"\S", _SEND_PLACE.pattern]


def parse(raw: str) -> tuple[q.Step, str] | None:
    s = q.fold(raw)
    whole = s.rstrip(" .!؟?،")
    shown = raw[:len(whole)]
    if _WHERE.fullmatch(whole):
        return q.Step("معرفة الموقع وفتحه على الخريطة", _where, "location"), "site"
    if _COPY_PLACE.fullmatch(whole):
        return q.Step("نسخ رابط الموقع", _copy_place, "location"), "say"
    m = _SEND_PLACE.match(whole)
    if m:
        return _send_place(shown[m.end():]), "mail"
    m = _ROUTE.match(whole)
    if m:
        to = shown[m.end():]
        url = "https://www.google.com/maps/dir/?api=1&destination=" + urllib.parse.quote(to, safe="")
        return q.Step(f"الطريق إلى {to}", lambda _s: q._show(url)), "site"
    m = _NEAR.fullmatch(whole)
    if m:
        what = shown[m.start(m.lastindex):m.end(m.lastindex)]
        return q.Step(f"البحث عن {what} بالقرب منك", lambda _s: q._show(_map(f"{what} بالقرب مني"))), "site"
    if _GCAL_OPEN.fullmatch(whole):
        return q.Step("فتح تقويم جوجل", lambda _s: q._show("https://calendar.google.com/calendar/r/agenda")), "site"
    m = _GCAL_ADD.fullmatch(whole)
    if m and q._bare(m.group(1)) != q._bare("الموعد"):
        return _gcal_step(shown[m.start(1):m.end(1)] + (" " + shown[m.start(2):] if m.group(2) else "")), "site"
    m = _NOTIFY.match(s)
    if m:
        return _notify_step(raw[m.end():].strip()), "notify"
    m = _IN_CODE.fullmatch(whole)
    if m:
        project = shown[m.start(1):m.end(1)]
        return q.Step(f"فتح مجلد {project} في VS Code", lambda _s: _open_folder(project, True)), "app"
    m = _DRIVE.fullmatch(whole)
    if m:
        root = Path(_LETTERS.get(m.group(1), m.group(1)).upper() + ":\\")
        if not root.exists():
            return office._say("فتح قرص", f"لا يوجد قرص {root} على هذا الجهاز."), "say"
        return q.Step(f"فتح القرص {root}", lambda _s: q._open(str(root))), "folder"
    m = _OPEN_FOLDER.match(whole)
    if m and q._bare(whole[m.end():]) not in q._FOLDERS:
        name = shown[m.end():]
        return q.Step(f"فتح مجلد {name}", lambda _s: _open_folder(name)), "folder"
    m = _OPEN_AND_WRITE.match(s)
    if m:
        app, text = m.group(1), raw[m.end():]
        kind = "xlsx" if re.search("اكس|excel", app) else "pptx" if re.search("بوينت|power", app) else "docx"
        return q.Step(f"إنشاء {_FILES[kind][0]} فيه: {text[:60]}",
                      lambda _s: _create(kind, "", extras.folder("Desktop"), text), "make_file"), "app"
    m = _MAKE_IT.match(s)
    step = _make_step(raw[m.end():]) if m else None
    return (step, "app") if step else None
