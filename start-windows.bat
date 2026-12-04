@echo off
cd /d "%~dp0"

echo.
echo  ============================================================
echo   Self-Service Ops Platform - Windows Launcher
echo   Web UI: http://127.0.0.1:8000
echo  ============================================================
echo.

REM ---- 1. Locate Python ----
REM Priority: existing venv > system python on PATH.
if exist ".venv\Scripts\python.exe" (
    echo [INFO] Using existing virtual environment.
    goto PY_READY
)
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.11+ and add to PATH.
    pause
    exit /b 1
)
echo [ERROR] Virtual environment missing. Run: python -m venv .venv
pause
exit /b 1

:PY_READY

REM ---- 2. venv ready (created during setup) ----
set PY=.venv\Scripts\python.exe
echo [1/4] venv ready

REM ---- 3. Install deps ----
echo [2/4] Installing dependencies...
"%PY%" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Dependency install failed. Check network and retry.
    pause
    exit /b 1
)

REM ---- 4. Frontend build ----
if not exist "web\dist\index.html" (
    echo [3/4] Frontend build missing, building...
    where npm >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Node.js not found. Install Node.js 18+ or obtain web\dist.
        pause
        exit /b 1
    )
    pushd web
    call npm install --no-audit --no-fund
    call npm run build:fast
    popd
) else (
    echo [3/4] Frontend build ready
)

REM ---- 5. .env ----
if not exist ".env" (
    echo [INFO] .env not found, copying from .env.example
    copy .env.example .env >nul
)

REM ---- 6. Port check ----
REM exit codes: 0=free, 2=occupied by other app, 3=platform already running
"%PY%" port_check.py
if errorlevel 3 goto ALREADY_RUNNING
if errorlevel 2 goto PORT_CONFLICT
goto START_SERVER

:ALREADY_RUNNING
start "" http://127.0.0.1:8000
echo.
echo [INFO] Platform is already running. Browser opened.
echo         If the page looks stale, press Ctrl+F5 to refresh.
echo         To stop it later, close the python.exe in Task Manager.
echo.
pause
exit /b 0

:PORT_CONFLICT
echo.
echo [ERROR] Port 8000 is occupied by another program.
echo         Close that program in Task Manager, then retry.
echo         Run diagnose.bat for details.
echo.
pause
exit /b 1

:START_SERVER
REM ---- 7. Start server ----
echo [4/4] Starting server...
echo.
echo  Login: admin / Admin@123456
echo  Press Ctrl+C to stop
echo.
start "" http://127.0.0.1:8000
"%PY%" serve.py

pause
