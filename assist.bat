@echo off
rem Opens each job you have to apply for yourself: letter on the clipboard, CV shown, page opened
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" apply.py --assist %*
echo.
pause
