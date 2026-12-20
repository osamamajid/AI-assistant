"""Email, contacts, appointments and follow-ups for the instant commands.

parse(raw) returns (Step, kind) or None. Emails are only prepared in Gmail;
sending is a separate command that always asks first.
"""
from __future__ import annotations

import datetime
import difflib
import json
import re
import time
import urllib.parse

from . import extras, focus
from . import quick as q

A = q._any
GMAIL = "https://mail.google.com/mail/"
MAX_URL = 7500
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.ASCII)

_EMAIL = A("ايميل", "إيميل", "الايميل", "الإيميل", "بريد", "بريد الكتروني", "رسالة ايميل", "رسالة بريد", "رسالة بريدية",
           "an email", "email", "a mail")
_WRITE_MAIL = re.compile(rf"(?:{A('اكتب', 'اكتب لي', 'أرسل', 'ارسل', 'ابعث', 'دز', 'جهز', 'حضر', 'write', 'send')})\s+{_EMAIL}(?!\w)\s*")
_SEND_NOW = re.compile(A("أرسل الايميل", "أرسل الإيميل", "ارسل الايميل الآن", "أرسله", "أرسل البريد", "ابعث الايميل",
                         "send the email", "send it"))
_SAVE_CONTACT = re.compile(rf"(?:{A('احفظ', 'سجل', 'أضف', 'save')})\s+(?:{_EMAIL}|{A('عنوان', 'جهة اتصال')})\s+(?=\S)")
_CONTACTS = re.compile(A("جهات الاتصال", "اعرض جهات الاتصال", "contacts"))
_READ_MAIL = re.compile(A("افتح ايميلاتي", "افتح الايميلات", "افتح ايميلات", "افتح بريدي", "افتح الرسائل الواردة",
                          "ايميلاتي", "شيك الايميل", "check my email", "open my email"))
_UNREAD = re.compile(A("افتح الايميلات الجديدة", "الايميلات الجديدة", "ايميلات جديدة", "هل عندي ايميلات جديدة",
                       "افتح الايميلات غير المقروءة", "الايميلات غير المقروءة", "unread emails", "open unread emails"))
_MAIL_FROM = re.compile(rf"{A('افتح ايميلات', 'افتح رسائل', 'ايميلات', 'emails from')}\s+(?:{A('من')}\s+)?(?=\S)")

_SUBJECT = re.compile(rf"(?<!\w)و?{A('بعنوان', 'عنوانه', 'عنوانها', 'موضوعه', 'بموضوع', 'الموضوع', 'subject')}(?!\w)\s*:?\s*")
_BODY = re.compile(rf"(?<!\w)و?{A('نصه', 'نصها', 'النص', 'محتواه', 'المحتوى', 'اكتب فيه', 'قل له', 'قل لها', 'يقول', 'body', 'saying')}"
                   r"(?!\w)\s*:?\s*")
_TOPIC = re.compile(rf"(?<!\w){A('عن', 'بخصوص', 'حول', 'يطلب', 'about')}(?!\w)\s*")


# ---- contacts --------------------------------------------------------
def contacts() -> dict:
    return extras._load("contacts.json", {})


def save_contact(name: str, email: str) -> str:
    book = contacts()
    old = book.get(q._bare(name))
    book[q._bare(name)] = {"name": name, "email": email}
    extras._save("contacts.json", book)
    return f"حفظت {name}: {email}" + (f" (بدل {old['email']})" if old and old["email"] != email else "")


def list_contacts() -> str:
    return "\n".join(f"{c['name']}: {c['email']}" for c in contacts().values()) or \
        "لا توجد جهات اتصال. مثال للحفظ: احفظ ايميل أحمد ahmed@example.com"


def _who(text: str) -> tuple[str, str]:
    """'إلى أحمد' or an address -> (shown name, address); the address is '' when unknown."""
    text = text.strip(" .،,:")
    hit = ADDRESS.search(text)
    if hit:
        return hit.group(), hit.group()
    s = q.fold(text)
    m = re.match(rf"{A('الى', 'to')}\s+|لل|ل\s*", s)
    name = text[m.end():].strip() if m else text
    book = contacts()
    for key in (q._bare(name), q._bare(text)):
        near = difflib.get_close_matches(key, book, 1, 0.85)
        if near:
            return book[near[0]]["name"], book[near[0]]["email"]
    return name, ""


# ---- email -----------------------------------------------------------
def split_mail(raw: str) -> dict:
    """'إلى أحمد بعنوان ... نصه ...' -> its parts. 'topic' is for the model to write about."""
    s = q.fold(raw)
    body = _BODY.search(s)
    head = body.start() if body else len(s)
    subject = _SUBJECT.search(s, 0, head)
    topic = None if subject or body else _TOPIC.search(s)
    end = subject.start() if subject else topic.start() if topic else head
    return {"to": raw[:end].strip(), "subject": raw[subject.end():head].strip(" .،,") if subject else "",
            "body": raw[body.end():].strip() if body else "", "topic": raw[topic.end():].strip(" .") if topic else ""}


def compose_url(to: str, subject: str, body: str) -> str:
    return GMAIL + "?" + urllib.parse.urlencode(
        {"view": "cm", "fs": "1", "to": to, "su": subject, "body": body}, quote_via=urllib.parse.quote)


def draft(topic: str, to: str) -> tuple[str, str]:
    """Let the local model write the email. Text only, so much quicker than a screen step."""
    from .local_agent import local_chat

    schema = {"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
              "required": ["subject", "body"], "additionalProperties": False}
    lang = "Arabic" if re.search("[\u0600-\u06ff]", topic) else "English"
    out = local_chat(f"Write a short, polite email in {lang}: 2 to 4 sentences plus greeting and closing. Use only facts "
                     "given. No placeholders like [name]; leave the sender's name out. Reply as JSON with subject and body.",
                     f"To: {to}\nAbout: {topic}", None, schema)
    d = json.loads(out)
    return str(d["subject"]).strip(), str(d["body"]).strip()


def _mail_step(raw: str) -> q.Step:
    p = split_mail(raw)
    name, email = _who(p["to"])
    if p["to"] and not email:
        return q.Step(f"إيميل إلى {name}", lambda _s: f"لا أعرف عنوان {name}. اكتب مثلًا: احفظ ايميل {name} name@example.com "
                                                       "ثم كرر الطلب.", "wait")

    def run(_screen):
        subject, body = p["subject"], p["body"]
        if p["topic"]:
            subject, body = draft(p["topic"], name)
        url, note = compose_url(email, subject, body), ""
        if len(url) > MAX_URL:
            import pyperclip

            pyperclip.copy(body)
            url, note = compose_url(email, subject, ""), " النص طويل، فنسخته لك: انقر داخل الرسالة ثم Ctrl+V."
        q._show(url)
        written = f"الموضوع: {subject}\n{body}\n" if p["topic"] else ""
        return f"{written}جهزت الإيميل في Gmail ولم أرسله. راجعه ثم اضغط إرسال، أو قل: أرسل الايميل.{note}"

    how = " (يكتبه النموذج، وقد يأخذ عدة دقائق)" if p["topic"] else ""
    return q.Step(f"تجهيز إيميل إلى {name or 'مستلم تحدده أنت'}{how}", run, "compose", smart=bool(p["topic"]))


def _send(screen) -> str | None:
    title = focus.current()[1]
    if "Gmail" not in title or not q._BROWSERS.search(title):
        return "لم أرسل شيئًا: نافذة الإيميل في Gmail ليست في المقدمة. انقر عليها ثم كرر الأمر."
    screen.key("ctrl+enter")
    return "ضغطت إرسال. تأكد من ظهور «تم إرسال الرسالة» في Gmail."


# ---- when ------------------------------------------------------------
_DAYS = {"الاثنين": 0, "الثلاثاء": 1, "الأربعاء": 2, "الاربعاء": 2, "الخميس": 3, "الجمعة": 4, "السبت": 5, "الأحد": 6,
         "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
_DAYS = {q.fold(k): v for k, v in _DAYS.items()}
_MONTHS = {q.fold(w): n for n, names in enumerate((
    "", "يناير|كانون الثاني|january", "فبراير|شباط|february", "مارس|اذار|march", "ابريل|نيسان|april", "مايو|ايار|may",
    "يونيو|حزيران|june", "يوليو|تموز|july", "اغسطس|اب|august", "سبتمبر|ايلول|september",
    "اكتوبر|تشرين الاول|october", "نوفمبر|تشرين الثاني|november", "ديسمبر|كانون الاول|december"))
    for w in names.split("|") if w}
_HOURS = {q.fold(w): n for n, w in enumerate((
    "", "الواحدة", "الثانية", "الثالثة", "الرابعة", "الخامسة", "السادسة", "السابعة", "الثامنة", "التاسعة", "العاشرة",
    "الحادية عشرة", "الثانية عشرة")) if w}


def _alt(words) -> str:
    return "(" + "|".join(sorted(words, key=len, reverse=True)) + ")"


_ON = rf"(?<!\w)(?:{A('في', 'on')}\s+)?(?:{A('يوم')}\s+)?"
_DAY_PATTERNS = (
    ("offset", re.compile(_ON + _alt([q.fold(w) for w in ("بعد غد", "بعد غدا", "بعد بكرة", "بعد باجر", "غدا", "غدن", "الغدن", "الغد", "غد", "بكرة",
                                                        "باجر", "اليوم", "الليلة", "tomorrow", "today")]) + r"(?!\w)")),
    ("weekday", re.compile(_ON + _alt(_DAYS) + rf"(?:\s+{A('القادم', 'القادمة', 'الجاي', 'الجاية', 'المقبل')})?(?!\w)")),
    ("iso", re.compile(_ON + r"(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")),
    ("date", re.compile(_ON + r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?!\d)")),
    ("month", re.compile(_ON + r"(\d{1,2})\s+" + _alt(_MONTHS) + r"(?:\s+(\d{4}))?(?!\w)")),
)
_TIME = re.compile(
    rf"(?<!\w)(?:(?:{A('على', 'في')}\s+)?{A('الساعة', 'ساعة', 'at')}\s+)(?:(\d{{1,2}})(?:[:.](\d\d))?|{_alt(_HOURS)})"
    rf"(?:\s*({A('ونصف', 'والنصف', 'و نصف', 'وربع', 'والربع', 'إلا ربع', 'الا ربعا')}))?"
    rf"(?:\s*(?:({A('صباحا', 'الصبح', 'الصباح', 'am')})|({A('مساء', 'مساءً', 'المساء', 'العصر', 'عصرا', 'الليل', 'ليلا', 'المغرب', 'ظهرا', 'الظهر', 'بعد الظهر', 'pm')})))?(?!\w)")


def when(raw: str, default_hour: int | None = None) -> tuple[float, str] | None:
    """Find a day and time anywhere in the text -> (timestamp, the text without them).

    None when there is no time to go on; ValueError (with a message for the user) when it is past or impossible."""
    s, now = q.fold(raw), datetime.datetime.now()
    cuts, day, rolls = [], None, 0

    for m in re.finditer(rf"(?<!\w){q._AFTER}\s+", s):
        got = q.duration(s[m.end():])
        if got:
            due, cut = time.time() + got[0], (m.start(), m.end() + got[1])
            if got[0] % 86400:
                return due, _without(raw, [cut])
            day, cuts = (now + datetime.timedelta(seconds=got[0])).date(), [cut]
            default_hour = now.hour if default_hour is None else default_hour
            break
    for kind, pattern in _DAY_PATTERNS if day is None else ():
        m = pattern.search(s)
        if not m:
            continue
        cuts = [m.span()]
        try:
            if kind == "offset":
                word = m.group(1)
                day = now.date() + datetime.timedelta(days=2 if word.startswith("بعد") else
                                                      0 if word in (q.fold("اليوم"), q.fold("الليلة"), "today") else 1)
            elif kind == "weekday":
                day, rolls = now.date() + datetime.timedelta(days=(_DAYS[m.group(1)] - now.weekday()) % 7), 7
            elif kind == "iso":
                day = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            else:
                month = int(m.group(2)) if kind == "date" else _MONTHS[m.group(2)]
                day = datetime.date(int(m.group(3) or now.year), month, int(m.group(1)))
                if not m.group(3) and day < now.date():
                    day = day.replace(year=now.year + 1)
        except ValueError:
            raise ValueError("هذا التاريخ غير صحيح.") from None
        break

    m = _TIME.search(s)
    if m:
        hour, minute = int(m.group(1)) if m.group(1) else _HOURS[m.group(3)], int(m.group(2) or 0)
        if hour > 23 or minute > 59:
            raise ValueError("هذا الوقت غير صحيح.")
        if m.group(4):
            minute = 30 if q.fold("نصف") in m.group(4) else 15
            if m.group(4).startswith(q.fold("إلا")):
                hour, minute = (hour - 1) % 24, 45
        if m.group(5):
            hour %= 12
        elif m.group(6) or (1 <= hour <= 6 and m.group(1) != "0"):  # bare 1-6 is taken as the afternoon
            hour = hour if hour >= 12 else hour + 12
        cuts.append(m.span())
    elif day is not None and default_hour is not None:
        hour, minute = default_hour, 0
    else:
        return None
    at = datetime.datetime.combine(day or now.date(), datetime.time(hour, minute))
    if at <= now:
        if day is not None and not rolls:
            raise ValueError(f"هذا الوقت مضى: {at:%Y-%m-%d %H:%M}.")
        at += datetime.timedelta(days=rolls or 1)
    return at.timestamp(), _without(raw, cuts)


def _without(raw: str, cuts: list) -> str:
    for a, b in sorted(cuts, reverse=True):
        raw = raw[:a] + " " + raw[b:]
    return re.sub(r"\s+", " ", raw).strip(" .،,:؟?!")


def day_and_clock(t: float) -> str:
    names = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
    d = datetime.datetime.fromtimestamp(t)
    return f"{names[d.weekday()]} {d:%Y-%m-%d} الساعة {d:%H:%M}"


# ---- appointments and follow-ups -------------------------------------
_ADD = re.compile(rf"(?:{A('سجل', 'أضف', 'احجز', 'ضع', 'حدد', 'عندي', 'لدي', 'add', 'book')}\s+(?:{A('لي')}\s+)?)"
                  rf"{A('موعد', 'موعدا', 'الموعد', 'موعيد', 'مواعيد', 'اجتماع', 'اجتماعا', 'an appointment', 'appointment', 'a meeting')}(?!\w)\s*")
_LIST = re.compile(A("مواعيدي", "ما هي مواعيدي", "ما هي موعدي", "ما هو موعدي", "موعدي", "اعرض المواعيد", "اعرض مواعيدي", "المواعيد", "my appointments"))
_TODAY = re.compile(A("مواعيد اليوم", "مواعيدي اليوم", "ما مواعيدي اليوم", "شنو مواعيدي اليوم", "today's appointments"))
_CANCEL = re.compile(rf"(?:{A('الغ', 'ألغ', 'الغي', 'احذف', 'cancel')})\s+{A('موعد', 'الموعد', 'اجتماع')}\s+(?=\S)")
_TO_CALENDAR = re.compile(A("أضف الموعد إلى التقويم", "أضف الموعد الى تقويم جوجل", "أضفه إلى التقويم", "add it to my calendar"))
_FOLLOW = re.compile(rf"(?:{A('تابع', 'متابعة', 'سجل متابعة', 'أضف متابعة', 'ذكرني بمتابعة', 'follow up')})\s+(?=\S)")
_FOLLOWS = re.compile(A("متابعاتي", "المتابعات", "اعرض المتابعات", "my follow ups"))
BEFORE = 30 * 60


def appointments() -> list[dict]:
    return sorted((a for a in extras._load("appointments.json", []) if a["at"] > time.time() - 3600), key=lambda a: a["at"])


def add_appointment(at: float, title: str) -> str:
    near = [a for a in appointments() if abs(a["at"] - at) < 1800]
    extras._save("appointments.json", appointments() + [{"at": at, "title": title}])
    early = at - BEFORE > time.time()
    extras.add_reminder(at - BEFORE if early else at, f"موعد {title} الساعة {extras.clock(at)}", appt=at)
    text = f"سجلت موعد {title}: {day_and_clock(at)}. سأذكّرك {'قبله بنصف ساعة' if early else 'في وقته'}."
    return text + (f" انتبه: عندك قريبًا منه {near[0]['title']} ({extras.clock(near[0]['at'])})." if near else "")


def list_appointments(today: bool = False) -> str:
    items = [a for a in appointments()
             if not today or datetime.date.fromtimestamp(a["at"]) == datetime.date.today()]
    return "\n".join(f"{day_and_clock(a['at'])}: {a['title']}" for a in items) or \
        ("لا توجد مواعيد اليوم." if today else "لا توجد مواعيد.")


def cancel_appointment(words: str) -> str:
    key = q._bare(words)
    hits = [a for a in appointments() if key in q._bare(a["title"])]
    if len(hits) != 1:
        return ("وجدت أكثر من موعد، اذكر اسمه كاملًا:\n" + "\n".join(a["title"] for a in hits)) if hits else \
            f"لم أجد موعدًا باسم {words}."
    extras._save("appointments.json", [a for a in appointments() if a != hits[0]])
    extras.drop_reminder(hits[0]["at"], hits[0]["title"])
    return f"ألغيت موعد {hits[0]['title']} ({day_and_clock(hits[0]['at'])})."


def calendar_url(at: float, title: str) -> str:
    start = datetime.datetime.fromtimestamp(at)
    dates = "/".join(f"{d:%Y%m%dT%H%M%S}" for d in (start, start + datetime.timedelta(hours=1)))
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(
        {"action": "TEMPLATE", "text": title, "dates": dates})


def _to_calendar(_screen) -> str:
    items = extras._load("appointments.json", [])
    if not items:
        return "سجل موعدًا أولًا."
    a = items[-1]
    q._show(calendar_url(a["at"], a["title"]))
    return f"فتحت موعد {a['title']} في تقويم جوجل. راجعه واضغط حفظ."


def _say(label: str, text: str) -> q.Step:
    return q.Step(label, lambda _s: text, "wait")


def _appointment_step(raw: str) -> q.Step:
    try:
        got = when(raw)
    except ValueError as e:
        return _say("تسجيل موعد", str(e))
    if not got:
        return _say("تسجيل موعد", "متى الموعد؟ مثال: سجل موعد طبيب الأسنان غدا الساعة 5")
    at, title = got
    title = re.sub(rf"^{A('مع')}\s+", "مع ", title) or "بدون اسم"
    return q.Step(f"تسجيل موعد {title}: {day_and_clock(at)}", lambda _s: add_appointment(at, title), "appointment")


def _follow_step(raw: str) -> q.Step | None:
    try:
        got = when(raw, 9)
    except ValueError as e:
        return _say("تسجيل متابعة", str(e))
    if not got:
        return _say("تسجيل متابعة", "متى أذكّرك؟ مثال: تابع مع أحمد بعد 3 أيام بخصوص العرض")
    at, text = got
    if not text:
        return None

    def run(_screen):
        extras.add_reminder(at, f"متابعة {text}", follow=True)
        return f"سأذكّرك بمتابعة {text}: {day_and_clock(at)}."

    return q.Step(f"تسجيل متابعة {text}: {day_and_clock(at)}", run, "reminder")


# ---- search inside a site --------------------------------------------
SEARCH = {"youtube.com": "https://www.youtube.com/results?search_query=", "www.google.com": "https://www.google.com/search?q=",
          "mail.google.com": GMAIL + "#search/", "maps.google.com": "https://www.google.com/maps/search/",
          "wikipedia.org": "https://ar.wikipedia.org/w/index.php?search=", "github.com": "https://github.com/search?q="}
_IN = A("في", "داخل", "على", "من", "in", "on")
_SEARCH_IN = re.compile(rf"{A('ابحث', 'ابحث لي', 'دور', 'دور لي', 'البحث', 'search')}\s+{_IN}\s+(.+?)\s+{A('عن', 'على', 'for')}\s+(?=\S)")
_PLAY_IN = re.compile(rf"(?:{A('شغل', 'شغل لي', 'ابحث عن', 'ابحث لي عن', 'دور على', 'ابحث', 'play', 'search for')})\s+(.+?)\s+{_IN}\s+(\S+)$")


def _site(name: str) -> str | None:
    hit = difflib.get_close_matches(q._bare(name), q._SITES, 1, 0.8)
    return next((u for host, u in SEARCH.items() if host in q._SITES[hit[0]]), None) if hit else None


def _search_step(raw: str, whole: str) -> q.Step | None:
    m = _SEARCH_IN.match(whole)
    if m:
        base, query = _site(m.group(1)), raw[m.end():len(whole)]
    else:
        m = _PLAY_IN.fullmatch(whole)
        base, query = (_site(m.group(2)), raw[m.start(1):m.end(1)]) if m else (None, "")
    if not base:
        return None
    url = base + urllib.parse.quote(query, safe="")
    return q.Step(f"البحث عن: {query}", lambda _s: q._show(url))


# ---- one request -----------------------------------------------------
FREE = [p.pattern for p in (_WRITE_MAIL, _SAVE_CONTACT, _ADD, _FOLLOW)]  # the rest is one text: never split at "و"


def parse(raw: str) -> tuple[q.Step, str] | None:
    s = q.fold(raw)
    whole = s.rstrip(" .!؟?،")
    if _SEND_NOW.fullmatch(whole):
        return q.Step("إرسال الإيميل المفتوح أمامك في Gmail", _send, "send_email"), "mail"
    for pattern, label, fn in ((_CONTACTS, "جهات الاتصال", list_contacts), (_LIST, "المواعيد", list_appointments),
                               (_TODAY, "مواعيد اليوم", lambda: list_appointments(True)),
                               (_FOLLOWS, "المتابعات", extras.list_follow_ups)):
        if pattern.fullmatch(whole):
            return q.Step(label, lambda _s, fn=fn: fn(), "wait"), "say"
    if _TO_CALENDAR.fullmatch(whole):
        return q.Step("فتح الموعد في تقويم جوجل", _to_calendar), "site"
    for pattern, label, part in ((_UNREAD, "فتح الإيميلات غير المقروءة", "#search/is%3Aunread"),
                                 (_READ_MAIL, "فتح البريد", "#inbox")):
        if pattern.fullmatch(whole):
            return q.Step(label, lambda _s, part=part: q._show(GMAIL + part)), "site"
    m = _SAVE_CONTACT.match(s)
    if m:
        hit = ADDRESS.search(raw, m.end())
        name = raw[m.end():hit.start()].strip(" :،,") if hit else ""
        name = re.sub(rf"\s+{A('هو', 'على')}$", "", name)
        if not name:
            return _say("حفظ عنوان", "اكتب الاسم ثم العنوان، مثل: احفظ ايميل أحمد ahmed@example.com"), "say"
        return q.Step(f"حفظ عنوان {name}: {hit.group()}", lambda _s: save_contact(name, hit.group()), "contact"), "say"
    m = _WRITE_MAIL.match(s)
    if m:
        return _mail_step(raw[m.end():]), "mail"
    m = _MAIL_FROM.match(s)
    if m:
        name, email = _who(raw[m.end():len(whole)])
        url = GMAIL + "#search/" + urllib.parse.quote(f"from:({email or name})", safe="")
        return q.Step(f"فتح إيميلات {name}", lambda _s: q._show(url)), "site"
    m = _ADD.match(s)
    if m:
        return _appointment_step(raw[m.end():]), "appointment"
    m = _CANCEL.match(s)
    if m:
        return q.Step(f"إلغاء موعد {raw[m.end():len(whole)]}",
                      lambda _s: cancel_appointment(raw[m.end():len(whole)]), "cancel_appointment"), "appointment"
    m = _FOLLOW.match(s)
    if m:
        step = _follow_step(raw[m.end():])
        return (step, "reminder") if step else None
    step = _search_step(raw, whole)
    return (step, "site") if step else None
