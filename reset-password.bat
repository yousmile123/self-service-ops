@echo off
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" (
    echo [ERROR] .venv not found. Run start-windows.bat first.
    pause
    exit /b 1
)
"%PY%" reset_password.py
if errorlevel 1 (
    echo [ERROR] Reset failed. Run diagnose.bat for details.
    pause
    exit /b 1
)
echo.
echo Done. Login with admin / Admin@123456
echo.
pause
