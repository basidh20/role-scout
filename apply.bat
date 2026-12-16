@echo off
rem Applies to the internships you marked Y in Internship_Tracker.xlsx
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" apply.py %*
echo.
pause
