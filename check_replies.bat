@echo off
rem Checks Gmail (read-only) for replies to your applications and updates the tracker
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" check_replies.py
echo.
pause
