@echo off
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
  call .venv\Scripts\activate
  python -m pip install -r requirements.txt
  python -m pip install -r requirements-voice.txt
) else (
  call .venv\Scripts\activate
)
rem Small screenshots: this PC has no GPU, and the local model is much faster with them
if not defined MOAWIN_MAX_EDGE set MOAWIN_MAX_EDGE=640
python -m moawin
