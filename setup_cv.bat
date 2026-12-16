@echo off
rem Reads your CV PDF(s) from my_cv and fills config\cv_master + the top part of config\profile.yaml
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" import_cv.py %*
echo.
pause
