"""Speaks replies aloud with the voices built into Windows. Offline; nothing is downloaded."""
from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading

WIN = sys.platform == "win32"
auto = False            # speak every reply (the app's "الرد بالصوت" setting)
NO_ARABIC = ("لا يوجد صوت عربي في ويندوز. لإضافته قل «أضف صوت عربي»، ثم اختر «إضافة أصوات» (Add voices) "
             "وابحث عن Arabic. بعدها أستعمله تلقائيًا.")

# Reads the text from stdin. 'probe' only tells whether a voice for the language exists.
_PS = r"""
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$v=[Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices|Where-Object{$_.Language -like 'LANG*'}|Select-Object -First 1
if(-not $v){exit 3}
if('MODE' -eq 'probe'){exit 0}
$text=[Console]::In.ReadToEnd()
$s=New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$s.Voice=$v
$as=[System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'}|Select-Object -First 1
$t=$as.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null,@($s.SynthesizeTextToStreamAsync($text)))
$t.Wait()
$p=New-Object System.Media.SoundPlayer([System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($t.Result))
if('MODE' -eq 'silent'){$t.Result.Size;exit 0}
$p.PlaySync()
"""
_queue: "queue.Queue[str]" = queue.Queue()
_proc: subprocess.Popen | None = None
_worker: threading.Thread | None = None
_lock = threading.Lock()
_busy = threading.Event()


def _start(lang: str, mode: str) -> subprocess.Popen:
    script = _PS.replace("LANG", lang).replace("MODE", mode)
    return subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", script], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000)


def language_of(text: str) -> str:
    return "ar" if re.search("[\u0600-\u06ff]", text) else "en"


def has_voice(lang: str) -> bool:
    if not WIN:
        return False
    p = _start(lang, "probe")
    p.communicate(b"", timeout=30)
    return p.returncode == 0


def tidy(text: str, limit: int = 3000) -> str:
    """Leave out what is unpleasant to hear: links, paths, symbols."""
    text = re.sub(r"https?://\S+|[A-Za-z]:\\\S+", " ", text)
    text = re.sub(r"[*_#«»\"`|<>\[\]{}]+", " ", text)
    return re.sub(r"[ \t]+", " ", text).strip()[:limit]


def say(text: str) -> None:
    """Queue text to be spoken; returns at once."""
    global _worker
    text = tidy(text)
    if not (WIN and text):
        return
    _busy.set()
    _queue.put(text)
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, daemon=True)
            _worker.start()


def _run() -> None:
    global _proc
    while True:
        text = _queue.get()
        _busy.set()
        try:
            _proc = _start(language_of(text), "play")
            _proc.communicate(text.encode("utf-8"))
        except OSError:
            pass
        _proc = None
        if _queue.empty():
            _busy.clear()


def speaking() -> bool:
    return _busy.is_set()


def stop() -> None:
    while not _queue.empty():
        try:
            _queue.get_nowait()
        except queue.Empty:
            break
    p = _proc
    if p is not None:
        p.kill()
    else:
        _busy.clear()
