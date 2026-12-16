@echo off
rem Test run: DeepSeek writes, Gemini fact-checks, on 10 real ads. Sends nothing, changes nothing.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" test_writers.py %*
echo.
pause
