@echo off
rem Builds the follow-up emails and saves copies in reports\sent_emails - sends nothing
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" followup.py --preview
echo.
pause
