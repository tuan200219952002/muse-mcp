@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || goto loi
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto loi
)
.venv\Scripts\python.exe server.py
:loi
pause
