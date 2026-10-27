@echo off
rem Applies to the internships you marked Y in Internship_Tracker.xlsx
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" apply.py %*
echo.
pause
