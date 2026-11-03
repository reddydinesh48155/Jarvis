@echo off
setlocal enabledelayedexpansion

echo ===================================================
echo   NOVA JARVIS Desktop Companion Launcher
echo ===================================================

cd /d "%~dp0"

set "VENV_PYTHON=.venv\Scripts\python.exe"

if exist "%VENV_PYTHON%" (
    echo [INFO] Using virtual environment Python: %VENV_PYTHON%
    "%VENV_PYTHON%" -m companion %*
) else (
    echo [INFO] Virtual environment not found at .venv. Using system Python...
    python -m companion %*
)

if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Companion exited with code %ERRORLEVEL%.
    pause
)

