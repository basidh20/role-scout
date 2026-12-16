@echo off
rem Lists email applications with no reply after 10 days and sends one follow-up each, after you confirm
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" followup.py %*
echo.
pause
