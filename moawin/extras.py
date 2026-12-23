"""What the instant commands do beyond opening things: files, reminders, notes, power."""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

WIN = sys.platform == "win32"
DATA = Path.home() / ".moawin"
_HIDE = 0x08000000 if WIN else 0  # no console window

_FOLDER_KEYS = {"Desktop": "Desktop", "Documents": "Personal", "Pictures": "My Pictures", "Music": "My Music",
                "Videos": "My Video", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}


def folder(name: str) -> Path:
    """The user's real Desktop, Documents... (they may have been moved to another drive)."""
    if WIN:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                path = Path(os.path.expandvars(winreg.QueryValueEx(k, _FOLDER_KEYS[name])[0]))
                if path.is_dir():
                    return path
        except (OSError, KeyError):
            pass
    return Path.home() / name


def _save(name: str, value) -> None:
    DATA.mkdir(exist_ok=True)
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA / name)


def _load(name: str, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ---- tidy a folder ---------------------------------------------------
KINDS = {
    "صور": "jpg jpeg png gif webp bmp svg ico heic tif tiff psd",
    "مستندات": "pdf doc docx xls xlsx ppt pptx txt rtf csv odt ods epub md",
    "فيديو": "mp4 mkv avi mov wmv webm m4v 3gp",
    "صوتيات": "mp3 wav m4a ogg flac aac opus",
    "ملفات مضغوطة": "zip rar 7z tar gz iso",
    "برامج": "exe msi apk msix appx",
}
_KIND = {"." + e: kind for kind, exts in KINDS.items() for e in exts.split()}


def tidy_plan(path: Path) -> list[tuple[Path, str]]:
    """Loose files that would move, with the folder each goes to. Folders and unknown types stay."""
    out = []
    for f in sorted(path.iterdir()):
        try:
            if f.is_file() and not f.name.startswith((".", "~$")) and f.suffix.lower() in _KIND \
                    and time.time() - f.stat().st_mtime > 60:  # may still be downloading
                out.append((f, _KIND[f.suffix.lower()]))
        except OSError:
            pass
    return out


def _free_name(path: Path) -> Path:
    n, new = 2, path
    while new.exists():
        new = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return new


def tidy(path: Path, files: list[tuple[Path, str]]) -> str:
    moves, failed, counts = [], 0, {}
    for f, kind in files:
        try:
            (path / kind).mkdir(exist_ok=True)
            dst = _free_name(path / kind / f.name)
            f.rename(dst)  # on Windows this never replaces an existing file
            moves.append([str(f), str(dst)])
            counts[kind] = counts.get(kind, 0) + 1
        except OSError:
            failed += 1
        if moves and len(moves) % 20 == 0:
            _save("last_tidy.json", moves)
    if moves:
        _save("last_tidy.json", moves)
    text = "، ".join(f"{k}: {n}" for k, n in counts.items()) or "لم أنقل شيئًا"
    if failed:
        text += f". تعذّر نقل {failed} (قد تكون مفتوحة)"
    return text + (". للرجوع قل: تراجع عن الترتيب." if moves else ".")


def undo_tidy() -> str:
    moves = _load("last_tidy.json", [])
    if not moves:
        return "لا يوجد ترتيب سابق لأتراجع عنه."
    back, left = 0, []
    for src, dst in reversed(moves):
        src, dst = Path(src), Path(dst)
        if not dst.exists():
            continue  # moved or deleted since
        try:
            if src.exists():
                raise OSError
            dst.rename(src)
            back += 1
        except OSError:
            left.append([str(src), str(dst)])
    for d in {Path(dst).parent for _, dst in moves}:
        try:
            d.rmdir()  # only succeeds when empty
        except OSError:
            pass
    _save("last_tidy.json", left)
    return f"أعدت {back} ملفًا إلى مكانه." + (f" وتعذّرت إعادة {len(left)}." if left else "")


# ---- find a file -----------------------------------------------------
_SKIP = {"node_modules", ".git", ".venv", "venv", "__pycache__", "site-packages", "appdata"}
_PROGRAMS = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".scr", ".com", ".lnk", ".reg", ".hta", ".jar", ".py"}


def find_files(words: list[str], fold, limit: float = 8) -> list[Path]:
    """Files in the user's folders whose name has every word, newest first."""
    end, hits = time.time() + limit, {}
    for name in _FOLDER_KEYS:
        for root, dirs, files in os.walk(folder(name)):
            dirs[:] = [d for d in dirs if d.lower() not in _SKIP and not d.startswith(".")]
            for f in files:
                low = fold(f)
                if all(w in low for w in words):
                    p = Path(root) / f
                    try:
                        hits[p] = p.stat().st_mtime
                    except OSError:
                        pass
            if time.time() > end:
                break
    return sorted(hits, key=hits.get, reverse=True)


def show_files(words: list[str], fold, open_it: bool, opener) -> str:
    hits = find_files(words, fold)
    if not hits:
        return "لم أجد ملفًا بهذا الاسم في سطح المكتب والتنزيلات والمستندات والصور والموسيقى والفيديو."
    if open_it and len(hits) == 1 and hits[0].suffix.lower() not in _PROGRAMS:
        opener(str(hits[0]))
        return f"فتحت {hits[0].name}"
    lines = "\n".join(str(p) for p in hits[:5])
    more = f"\nو{len(hits) - 5} غيرها." if len(hits) > 5 else ""
    hint = "\nقل الاسم كاملًا لأفتحه." if open_it and len(hits) > 1 else ""
    return f"وجدت {len(hits)}:\n{lines}{more}{hint}"


# ---- reminders -------------------------------------------------------
_lock = threading.Lock()


def add_reminder(due: float, text: str, **more) -> None:
    with _lock:
        _save("reminders.json", _load("reminders.json", []) + [{"due": due, "text": text, **more}])


def drop_reminder(appt: float, title: str) -> None:
    """Remove the reminder of a cancelled appointment."""
    with _lock:
        _save("reminders.json", [r for r in _load("reminders.json", [])
                                 if not (r.get("appt") == appt and title in r["text"])])


def list_follow_ups() -> str:
    items = sorted((r for r in _load("reminders.json", []) if r.get("follow")), key=lambda r: r["due"])
    return "\n".join(f"{clock(r['due'])}: {r['text']}" for r in items) or "لا توجد متابعات."


def due_reminders() -> list[dict]:
    """Take out the reminders whose time has come."""
    with _lock:
        items = _load("reminders.json", [])
        ready = [r for r in items if r["due"] <= time.time()]
        if ready:
            _save("reminders.json", [r for r in items if r not in ready])
    return ready


def list_reminders() -> str:
    items = sorted(_load("reminders.json", []), key=lambda r: r["due"])
    return "\n".join(f"{clock(r['due'])}: {r['text']}" for r in items) or "لا توجد تذكيرات."


def clear_reminders() -> str:
    with _lock:  # reminders of appointments and follow-ups stay
        items = _load("reminders.json", [])
        keep = [r for r in items if r.get("appt") or r.get("follow")]
        n = len(items) - len(keep)
        _save("reminders.json", keep)
    return f"ألغيت {n} من التذكيرات." if n else "لا توجد تذكيرات."


def clock(t: float) -> str:
    d = datetime.datetime.fromtimestamp(t)
    return f"{d:%H:%M}" if d.date() == datetime.date.today() else f"{d:%Y-%m-%d %H:%M}"


# ---- notes -----------------------------------------------------------
def add_note(text: str) -> str:
    path = folder("Documents") / "ملاحظات معاون.txt"
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  {text}\n")
    return f"سجلتها في {path}"


def read_notes() -> str:
    try:
        lines = (folder("Documents") / "ملاحظات معاون.txt").read_text(encoding="utf-8").strip().splitlines()
    except OSError:
        lines = []
    return "\n".join(lines[-8:]) or "لا توجد ملاحظات."


# ---- the computer ----------------------------------------------------
def battery() -> str:
    if not WIN:
        return "هذا الأمر يعمل على ويندوز فقط."
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_byte), ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]

    s = Status()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))
    if s.percent > 100:
        return "لا توجد بطارية في هذا الجهاز."
    return f"البطارية {s.percent}%، " + ("موصولة بالشاحن." if s.ac == 1 else "غير موصولة بالشاحن.")


def brightness(change: int) -> str:
    ps = ("$b=(Get-CimInstance -Namespace root/WMI WmiMonitorBrightness -ErrorAction Stop|Select -First 1).CurrentBrightness;"
          f"$n=[Math]::Max(10,[Math]::Min(100,$b+({change})));"
          "Get-CimInstance -Namespace root/WMI WmiMonitorBrightnessMethods -ErrorAction Stop|Select -First 1|"
          "Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{Timeout=[uint32]1;Brightness=[byte]$n}|Out-Null;$n")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "$ErrorActionPreference='Stop';" + ps],
                       capture_output=True, text=True, timeout=20, creationflags=_HIDE)
    n = r.stdout.strip()
    return f"السطوع الآن {n}%" if r.returncode == 0 and re.fullmatch(r"\d+", n) else "هذه الشاشة لا تسمح بتغيير السطوع."


def lock() -> None:
    import ctypes

    ctypes.windll.user32.LockWorkStation()


def screen_off() -> None:
    """Turn the display off; moving the mouse or a key brings it back. Nothing is closed or locked."""
    import ctypes

    ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)  # broadcast: monitor power off


def power(restart: bool) -> None:
    # No delay: with one, Windows force-closes programs and unsaved work is lost
    subprocess.run(["shutdown", "/r" if restart else "/s", "/t", "0"], creationflags=_HIDE)
