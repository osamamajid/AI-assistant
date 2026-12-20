"""Gets used to the user's voice: a few sentences read aloud set the microphone and the words that are often misheard."""
from __future__ import annotations

import difflib
import re

from . import extras
from . import quick as q

SENTENCES = ("افتح الآلة الحاسبة واحسب خمسة عشر ضرب أربعة وعشرين", "ابحث في يوتيوب عن وصفة كبسة",
             "سجل موعد الطبيب غدا الساعة الخامسة", "أنشئ مجلد العقود في المستندات", "ذكرني بعد عشر دقائق أن أتصل بأحمد")
_ASK = re.compile(q._any("درب صوتي", "دربني على صوتي", "تدريب الصوت", "تدريب صوتي", "درب الصوت", "تعلم صوتي",
                         "تعرف على صوتي", "train my voice"))


# The app puts its own versions of these three here
def tell(text: str) -> None:
    print(text)


def listening(on: bool) -> None:
    pass


def stopped() -> bool:
    return False


def _words(text: str) -> list[str]:
    return [w for w in (re.sub(r"\W", "", q.fold(w)) for w in text.split()) if w]


def fixes() -> dict[str, str]:
    """Misheard word -> what the user had said."""
    saved = extras._load("voice.json", {}).get("fixes", {})
    return {k: v for k, v in saved.items() if isinstance(v, str)} if isinstance(saved, dict) else {}


def compare(said: str, heard: str) -> dict[str, str]:
    """Words that came out as another word. Numbers and words used in other commands are never replaced."""
    want, got, out = _words(said), _words(heard), {}
    ours = set(q._HEARD) | {w for s in SENTENCES for w in _words(s)} | set(q._APPS) | set(q._SITES) | set(q._NUM)
    for op, a, b, c, d in difflib.SequenceMatcher(None, want, got, False).get_opcodes():
        if op == "replace" and b - a == d - c:
            for w, g in zip(want[a:b], got[c:d]):
                near = difflib.SequenceMatcher(None, w, g).ratio()
                if len(g) >= 3 and near >= 0.5 and g not in ours and not re.search(r"\d", g + w) and w not in q._NUM:
                    out[g] = w
    return out


def understood(said: str, heard: str) -> bool:
    said, heard = q.digits(said), q.digits(heard)
    labels = [[q.fold(s.label) for s in q.plan(t) or []] for t in (said, heard)]
    return bool(labels[0]) and labels[0] == labels[1] or \
        difflib.SequenceMatcher(None, _words(said), _words(heard)).ratio() > 0.85


def run(_screen=None) -> str:
    from . import voice

    if voice.backend() != "whisper":
        return "التدريب يحتاج مكتبة الصوت: pip install -r requirements-voice.txt"
    listening(True)
    learned, good, done = {}, 0, 0
    try:
        voice._model()
        tell(f"سأعرض {len(SENTENCES)} جمل. اقرأ كل جملة بصوتك المعتاد بعد ظهورها.")
        for n, said in enumerate(SENTENCES, 1):
            if stopped():
                return "أوقفت التدريب. لم يتغير شيء."
            tell(f"({n}/{len(SENTENCES)}) اقرأ: {said}")
            heard = voice.hear_for_training()
            if heard is None:
                tell("لم أسمع شيئًا. اقترب من الميكروفون. سأنتقل إلى الجملة التالية.")
                continue
            done += 1
            good += understood(said, heard)
            learned.update(compare(said, heard))
            tell(f"سمعت: {heard}")
    finally:
        listening(False)
    if not done:
        return "لم أسمع صوتك في أي جملة. تأكد من أن الميكروفون يعمل ثم أعد: درّب صوتي"
    data = extras._load("voice.json", {})
    data["fixes"] = {**fixes(), **learned}
    data["quietest"] = voice.quietest()
    extras._save("voice.json", data)
    words = f" وحفظت {len(learned)} من الكلمات التي أخطأت فيها لأصححها لاحقًا." if learned else ""
    return f"انتهى التدريب: فهمت {good} من {len(SENTENCES)} جمل.{words}"


def parse(whole: str) -> tuple[q.Step, str] | None:
    return (q.Step("التدريب على صوتك", run, "wait"), "say") if _ASK.fullmatch(whole) else None
