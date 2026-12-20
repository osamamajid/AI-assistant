"""Speech to text for the microphone button.

Preferred (free, offline): faster-whisper running on this computer, recording
with sounddevice. The audio never leaves the machine. The first use downloads
the speech model once (about 460 MB for "small").

Fallback: SpeechRecognition's free Google recognizer, which sends the audio
to Google. Without either, the app still works by typing.
"""
from __future__ import annotations

import os
import re
import sys
import threading
from pathlib import Path

WHISPER_MODEL = os.environ.get("MOAWIN_WHISPER", "small")  # tiny | base | small | medium
# Steers the recognizer towards the wording of the commands
ARABIC_HINT = ("افتح الآلة الحاسبة. احسب 15 ضرب 24. ابحث في يوتيوب عن وصفة. ارفع الصوت. اخفض الصوت. افتح المفكرة واكتب. "
               "سجل موعد الطبيب غدا الساعة الخامسة. ما هي مواعيدي؟ رتب التنزيلات. ذكرني بعد 10 دقائق. التقط صورة للشاشة. أغلق النافذة.")
# The installed app carries the speech model with it, so it never has to download one
_BUNDLED = Path(getattr(sys, "_MEIPASS", "")) / "whisper-small"
QUIETEST = 0.002  # some laptop microphones deliver speech at only 0.004 to 0.012
_whisper = None
_loading = threading.Lock()


def _model():
    global _whisper
    with _loading:
        if _whisper is None:
            from faster_whisper import WhisperModel

            packed = getattr(sys, "frozen", False) and WHISPER_MODEL == "small" and _BUNDLED.is_dir()
            _whisper = WhisperModel(str(_BUNDLED) if packed else WHISPER_MODEL, device="auto", compute_type="int8")
    return _whisper


def backend() -> str | None:
    try:
        import faster_whisper  # noqa: F401
        import sounddevice  # noqa: F401
        return "whisper"
    except Exception:
        pass
    try:
        import speech_recognition  # noqa: F401
        import pyaudio  # noqa: F401
        return "google"
    except Exception:
        return None


def available() -> bool:
    return backend() is not None


def _without_hum(audio, rate: int = 16000):
    """Remove the mains hum and fan rumble below speech; on cheap microphones they are over half the sound."""
    import numpy as np

    freq = np.fft.rfftfreq(len(audio), 1 / rate)
    return np.fft.irfft(np.fft.rfft(audio) * np.clip((freq - 72) / 48, 0, 1), len(audio)).astype("float32")


def _level(block) -> float:
    import numpy as np

    return float(np.sqrt(np.mean(_without_hum(block[:, 0]) ** 2)))


def _louder(audio):
    """Clean a recording and bring it up to a normal level, or quiet speech is taken for silence."""
    import numpy as np

    audio = _without_hum(audio)
    peak = float(np.percentile(np.abs(audio), 99.5))
    return np.clip(audio * min(40.0, max(1.0, 0.4 / max(peak, 1e-6))), -1, 1).astype("float32")


def _record(max_seconds: float = 20, silence_after: float = 1.2, rate: int = 16000):
    """Record until the speaker pauses. Returns float32 mono audio."""
    import numpy as np
    import sounddevice as sd

    block = int(rate * 0.1)
    chunks, spoke, quiet, noise = [], False, 0.0, None
    with sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=block) as stream:
        for i in range(int(max_seconds * 10)):
            data, _ = stream.read(block)
            level = _level(data)
            chunks.append(data.copy())
            if i < 4:  # first 0.4 s: measure background noise
                noise = level if noise is None else min(noise, level)
                continue
            if level > min(0.05, max(QUIETEST, (noise or 0) * 2)):
                spoke, quiet = True, 0.0
            elif spoke:
                quiet += 0.1
                if quiet >= silence_after:
                    break
            elif i > 80:  # 8 s of nothing
                break
    return _louder(np.concatenate(chunks)[:, 0]) if spoke else np.zeros(0, dtype="float32")


def _listen_whisper(language: str, recorded) -> str:
    # Load while the user speaks; loading first used to swallow the start of the sentence
    threading.Thread(target=_model, daemon=True).start()
    audio = _record()
    recorded()
    if audio.size < 1600:
        return ""
    lang = language.split("-")[0]
    # No voice filter: it threw away whole sentences from quiet microphones, and _record only returns speech
    segments, _ = _model().transcribe(audio, language=lang, condition_on_previous_text=False,
                                      initial_prompt=ARABIC_HINT if lang == "ar" else None)
    return " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8 or s.avg_logprob > -0.7).strip()


def _listen_google(language: str) -> str:
    import speech_recognition as sr

    r = sr.Recognizer()
    with sr.Microphone() as source:
        r.adjust_for_ambient_noise(source, duration=0.4)
        audio = r.listen(source, timeout=8, phrase_time_limit=20)
    try:
        return r.recognize_google(audio, language=language)
    except sr.UnknownValueError:
        return ""


def listen(language: str = "ar-SA", recorded=lambda: None) -> str:
    """recorded() is called when the microphone is off and the speech is being worked out."""
    b = backend()
    if b == "whisper":
        return _listen_whisper(language, recorded)
    if b == "google":
        return _listen_google(language)
    raise RuntimeError("لا توجد مكتبة صوت. ثبّت: pip install faster-whisper sounddevice")


# ---- wake word: "يا معاون افتح الآلة الحاسبة" -------------------------
def after_wake(text: str) -> str | None:
    """What follows the assistant's name ('' when only the name was said); None when it was not called."""
    import difflib

    from .quick import fold

    words = text.replace("،", " ").replace(",", " ").split()
    plain = [re.sub(r"\W", "", fold(w)) for w in words]
    called = bool(plain) and plain[0] in ("يا", "hey")
    i = 1 if called else 0
    if len(plain) <= i:
        return None
    near = difflib.SequenceMatcher(None, plain[i], "معاون").ratio()
    if plain[i] in ("معاون", "moawin") or (called and near >= 0.75):
        return " ".join(words[i + 1:]).strip(" .!؟?")
    return None


def _utterances(muted, stopped, rate: int = 16000):
    """Yield each stretch of speech (0.5 to 12 s) heard while not muted."""
    import numpy as np
    import sounddevice as sd

    block = int(rate * 0.1)
    while not stopped():
        before, chunks, quiet, levels, long = [], [], 0, [], False
        with sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=block) as stream:
            while not stopped():
                data, _ = stream.read(block)
                if muted():
                    before, chunks, quiet, long = [], [], 0, False
                    continue
                level = _level(data)
                levels = (levels + [level])[-50:]
                loud = level > min(0.05, max(QUIETEST, sorted(levels)[len(levels) // 5] * 2))
                if not chunks:
                    before = (before + [data.copy()])[-4:]
                    if loud:
                        chunks, quiet = before, 0
                    continue
                if not long:
                    chunks.append(data.copy())
                quiet = 0 if loud else quiet + 1
                long = long or len(chunks) > 120  # a video or a conversation, not a command
                if quiet >= 9:
                    if not long and len(chunks) - quiet >= 9:
                        break
                    before, chunks, quiet, long = [], [], 0, False
        if chunks and not stopped():
            yield _louder(np.concatenate(chunks)[:, 0])


def watch(language, muted, stopped, called) -> None:
    """Wait for the assistant's name until stopped(). called(rest) gets the words after it. Audio stays on this PC."""
    for audio in _utterances(muted, stopped):
        lang = language().split("-")[0]
        segments, _ = _model().transcribe(audio, language=lang, condition_on_previous_text=False,
                                          initial_prompt="يا معاون." if lang == "ar" else None)
        # drop what was guessed from noise
        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0)
        rest = after_wake(text)
        if rest is not None and not muted() and not stopped():
            called(rest)
