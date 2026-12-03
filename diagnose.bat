@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" (
    echo [ERROR] .venv not found. Run start-windows.bat first.
    pause
    exit /b 1
)
"%PY%" diagnose.py
echo.
pause
