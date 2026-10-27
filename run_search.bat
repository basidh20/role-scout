@echo off
rem Finds new internships and updates Internship_Tracker.xlsx (runs every 12 hours via Task Scheduler)
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" search.py
