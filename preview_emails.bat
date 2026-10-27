@echo off
rem Builds the emails for the jobs you marked Y and saves copies in reports\sent_emails - sends nothing
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" apply.py --preview %*
echo.
pause
