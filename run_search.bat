@echo off
rem Finds new internships, checks replies and updates Internship_Tracker.xlsx
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" search.py
echo.
pause
