@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" jarvis_desktop.py
) else if exist ".venv\Scripts\python.exe" (
    start "" ".venv\Scripts\python.exe" jarvis_desktop.py
) else (
    echo Virtual environment not found. Falling back to system python...
    python jarvis_desktop.py
)

endlocal
