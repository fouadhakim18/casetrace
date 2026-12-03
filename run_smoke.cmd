@echo off
rem Small live run: the 8 sample dossiers with the hybrid and single-pass methods (about 30 model calls).
rem It checks that your key works and records runs that the interface can replay.
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\evaluate.py --live --split demo --modes offline,baseline,hybrid --log artifacts\smoke.log
echo.
echo Log saved to artifacts\smoke.log
pause
