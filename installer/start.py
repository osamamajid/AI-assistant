"""Entry point of the packaged Windows app. `Moawin.exe --selftest report.txt [speech.wav]` checks the package."""
import os
import sys

for name in ("stdout", "stderr"):  # a windowed program has neither, and some libraries write to them
    if getattr(sys, name) is None:
        setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
os.environ.setdefault("MOAWIN_MAX_EDGE", "640")  # the free model is much faster with small screenshots


def selftest(report: str, wav: str | None) -> int:
    import traceback

    os.environ["HF_HUB_OFFLINE"] = "1"  # the speech model must come from the package
    lines, bad = [], 0

    def check(name, fn):
        nonlocal bad
        try:
            lines.append(f"ok   {name}: {fn()}")
        except Exception:
            bad += 1
            lines.append(f"FAIL {name}: {traceback.format_exc()}")

    def speech_model():
        from moawin import voice
        if voice.backend() != "whisper":
            import faster_whisper  # noqa: F401
            import sounddevice  # noqa: F401
        model = voice._model()
        if not wav:
            return "loaded"
        # Hand over plain samples, as the microphone does
        import wave

        import numpy as np
        with wave.open(wav) as w:
            rate, sound = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768
        sound = np.interp(np.arange(0, len(sound) / rate, 1 / 16000), np.arange(len(sound)) / rate, sound)
        segments, _ = model.transcribe(sound.astype("float32"), language="en", vad_filter=True)
        text = " ".join(s.text for s in segments).strip()
        assert "calculator" in text.lower(), text
        return text

    def commands():
        from moawin import quick
        steps = quick.plan("افتح الآلة الحاسبة واحسب 15 ضرب 24")
        assert steps and len(steps) == 2, steps
        return [s.label for s in steps]

    def window():
        from moawin.app import App
        app = App()
        app.show("chat")
        app.root.update()
        app.show("settings")
        app.root.update()
        size = app.panel.winfo_width(), app.panel.winfo_height()
        app.quit()
        return size

    def claude():
        import anthropic
        anthropic.Anthropic(api_key="test")
        return anthropic.__version__

    def new_files():
        import pathlib
        import tempfile

        from moawin import newfile
        where = pathlib.Path(tempfile.mkdtemp())
        for make, name in ((newfile.word, "a.docx"), (newfile.excel, "a.xlsx"), (newfile.powerpoint, "a.pptx")):
            make(where / name, "السلام عليكم")
        return [p.stat().st_size for p in where.iterdir()]

    for name, fn in (("speech", speech_model), ("commands", commands), ("window", window), ("claude", claude),
                     ("new files", new_files)):
        check(name, fn)
    with open(report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return bad


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        os._exit(selftest(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None))
    from moawin.app import main

    main()
