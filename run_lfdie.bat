@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [L-FDIE] Virtual environment not found at .venv\Scripts\python.exe
    echo Create it first:
    echo   python -m venv .venv
    echo   .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

echo [L-FDIE] Launching local forensic workstation...
".venv\Scripts\python.exe" -m src.launcher
endlocal
