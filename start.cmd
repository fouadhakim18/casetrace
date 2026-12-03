@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.cmd first.
  pause
  exit /b 1
)
echo Open http://127.0.0.1:8768 in your browser. Press Ctrl+C to stop.
.venv\Scripts\python.exe run.py
pause
