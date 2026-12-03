@echo off
rem Installs or updates the Python packages CaseTrace needs.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || (echo Python 3.10+ is required. & pause & exit /b 1)
)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt || (pause & exit /b 1)
.venv\Scripts\python.exe scripts\generate_benchmark.py
echo.
echo Setup finished. Double-click start.cmd to open the interface.
pause
