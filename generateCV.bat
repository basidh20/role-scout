@echo off
rem Makes a CV tailored to each job you marked Y (cv\tailored) so you can check it before apply.bat
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" generate_cv.py %*
echo.
pause
