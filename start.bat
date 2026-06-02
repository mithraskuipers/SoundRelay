@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

REM ─────────────────────────────────────────────────────────────
REM  SoundRelay — Windows launcher
REM ─────────────────────────────────────────────────────────────

set "SCRIPT_DIR=%CD%"
set "PID_FILE=%SCRIPT_DIR%\.soundrelay.pid"
set "LOG_FILE=%SCRIPT_DIR%\soundrelay.log"
set "SERVER=%SCRIPT_DIR%\server.py"

if "%PORT%"=="" set "PORT=3000"

REM ── args ────────────────────────────────────────────────────

set "DAEMON=false"

if /i "%1"=="--daemon" set "DAEMON=true"
if /i "%1"=="-d" set "DAEMON=true"

if /i "%1"=="--stop" goto stop_daemon
if /i "%1"=="-s" goto stop_daemon

if /i "%1"=="--help" goto help
if /i "%1"=="-h" goto help

REM ── check server ────────────────────────────────────────────

if not exist "%SERVER%" (
    echo [ERROR] server.py not found
    pause
    exit /b 1
)

REM ── find python ─────────────────────────────────────────────

set "PYTHON="

where python >nul 2>&1
if %ERRORLEVEL%==0 set "PYTHON=python"

if "%PYTHON%"=="" (
    py -3 --version >nul 2>&1
    if %ERRORLEVEL%==0 set "PYTHON=py -3"
)

if "%PYTHON%"=="" (
    echo [ERROR] Python 3 not found
    pause
    exit /b 1
)

REM ── activate venv ───────────────────────────────────────────

if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
    echo [OK] Activated virtual environment
)

REM ── dependencies ────────────────────────────────────────────

echo Checking dependencies...

%PYTHON% -c "import flask" >nul 2>&1
if errorlevel 1 (
    echo Installing flask...
    %PYTHON% -m pip install flask
)

%PYTHON% -c "import flask_socketio" >nul 2>&1
if errorlevel 1 (
    echo Installing flask-socketio...
    %PYTHON% -m pip install flask-socketio
)

REM ── get LAN IP ──────────────────────────────────────────────

for /f %%i in ('
    %PYTHON% -c "import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.connect(('8.8.8.8',80));print(s.getsockname()[0])"
') do (
    set "LAN_IP=%%i"
)

if "%LAN_IP%"=="" set "LAN_IP=<your-ip>"

echo.
echo ===========================================================
echo   SoundRelay is running
echo ===========================================================
echo   Localhost  ->  http://localhost:%PORT%
echo   Network    ->  http://%LAN_IP%:%PORT%
echo.
echo   /controller.html
echo   /speaker.html
echo   /local.html
echo ===========================================================
echo.

REM ── daemon mode ─────────────────────────────────────────────

if /i "%DAEMON%"=="true" goto daemon

REM ── foreground ──────────────────────────────────────────────

echo Starting in foreground...
echo.

%PYTHON% "%SERVER%"

pause
exit /b

REM ── daemon ──────────────────────────────────────────────────

:daemon

echo Starting in background...

powershell -WindowStyle Hidden -Command ^
"$p = Start-Process cmd -ArgumentList '/c %PYTHON% \"%SERVER%\" > \"%LOG_FILE%\" 2>&1' -PassThru; $p.Id" > "%PID_FILE%"

set /p PID=<"%PID_FILE%"

echo Started with PID %PID%
exit /b

REM ── stop ────────────────────────────────────────────────────

:stop_daemon

if not exist "%PID_FILE%" (
    echo No PID file found
    pause
    exit /b
)

set /p PID=<"%PID_FILE%"

taskkill /PID %PID% /F

del "%PID_FILE%" >nul 2>&1

echo Stopped PID %PID%
pause
exit /b

REM ── help ────────────────────────────────────────────────────

:help
echo.
echo Usage:
echo.
echo   start.bat
echo   start.bat --daemon
echo   start.bat --stop
echo.
pause
exit /b