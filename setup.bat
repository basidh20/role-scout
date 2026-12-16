@echo off
rem One-time setup: a private Python for the agent, its packages, your .env file and the my_cv folder
cd /d "%~dp0"
echo.
echo === Role Scout - one-time setup ===
echo.
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python --version >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo Python was not found.
  echo Install Python 3.11 or newer from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" on the first screen. Then run setup.bat again.
  echo.
  pause
  exit /b 1
)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo Your Python is too old. Install Python 3.11 or newer from https://www.python.org/downloads/
  echo.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Creating the .venv folder - a private Python just for this agent...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Could not create the .venv folder.
    pause
    exit /b 1
  )
)
echo Installing packages - takes a minute or two...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet --disable-pip-version-check
".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet --disable-pip-version-check
if errorlevel 1 (
  echo Package install failed. Check your internet connection and run setup.bat again.
  echo.
  pause
  exit /b 1
)
if not exist "my_cv" mkdir my_cv
if not exist "config\cv_master" mkdir "config\cv_master"
if not exist "config\profile.yaml" (
  copy "config\profile.example.yaml" "config\profile.yaml" >nul
  echo Created config\profile.yaml - setup_cv.bat fills it in from your CV.
)
if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo.
  echo Created your .env file. Notepad opens it now: paste your Gmail app password and API keys,
  echo then save and close Notepad. SETUP.md says where to get each one.
  notepad ".env"
) else (
  echo .env already exists - left as it is.
)
echo.
echo Setup done.
echo Next: put your CV PDF in the my_cv folder and double-click setup_cv.bat.
echo.
pause
