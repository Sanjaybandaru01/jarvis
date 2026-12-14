@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   J.A.R.V.I.S AI - Setup ^& Launcher
echo ============================================

if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo Created .env from .env.example. Add your GROQ_API_KEY in Settings after launch.
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 -m venv .venv
    ) else (
        python -m venv .venv
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Python 3.11+ is required. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo Checking/installing dependencies (this may take a minute on first run)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
".venv\Scripts\python.exe" -m pip install -r requirements-desktop.txt

echo Launching J.A.R.V.I.S AI...
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" jarvis_desktop.py
) else (
    start "" ".venv\Scripts\python.exe" jarvis_desktop.py
)

endlocal
