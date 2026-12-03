@echo off
rem Reduced benchmark for the Groq free tier: 30 held-out dossiers, 3 methods.
rem The daily quota stops it after a few dossiers. Run it again each day: it resumes where it stopped.
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\evaluate.py --live --split test --limit 30 --modes baseline,hybrid,agents --max-failures 2 --log artifacts\benchmark.log
.venv\Scripts\python.exe scripts\make_report.py
echo.
echo Results so far: docs\RESULTS.md and the Benchmark tab of the interface.
pause
