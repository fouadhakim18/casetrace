@echo off
rem Full benchmark on the 160 held-out dossiers with every method (about 1,600 model calls).
rem Safe to stop and start again: finished dossiers are skipped and answers are cached.
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\evaluate.py --live --split test --log artifacts\benchmark.log
.venv\Scripts\python.exe scripts\make_report.py
echo.
echo Log saved to artifacts\benchmark.log. Results: docs\RESULTS.md and the Benchmark tab of the interface.
pause
