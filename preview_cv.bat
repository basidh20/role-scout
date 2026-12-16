@echo off
rem Prints your base CV(s) from config\cv_master into cv\master_preview - use after editing them
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" generate_cv.py --masters
echo.
pause
