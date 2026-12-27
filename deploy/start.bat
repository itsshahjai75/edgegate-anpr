@echo off
setlocal enabledelayedexpansion

set "ROOT_DIR=%~dp0.."
set "BACKEND_DIR=%ROOT_DIR%\backend"
set "WEB_DIR=%ROOT_DIR%\web"

echo === EdgeGate ANPR Edge Server Startup ===

if not exist "%WEB_DIR%\dist\index.html" (
    where npm >nul 2>&1
    if %errorlevel%==0 (
        echo [1/3] Building Web Admin UI...
        pushd "%WEB_DIR%"
        call npm.cmd install
        call npm.cmd run build
        popd
    )
)

set "PYTHON_EXE=%BACKEND_DIR%\.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [2/3] Creating Python virtual environment...
    python -m venv "%BACKEND_DIR%\.venv"
    "%PYTHON_EXE%" -m pip install --upgrade pip
    "%PYTHON_EXE%" -m pip install -r "%BACKEND_DIR%\requirements.txt"
)

if not defined ANPR_PORT set "ANPR_PORT=18472"
set "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True"
set "PADDLE_PDX_CACHE_HOME=%BACKEND_DIR%\models\.paddlex"
set "FLAGS_use_mkldnn=0"
set "ANPR_SUPERVISED=1"

"%PYTHON_EXE%" -c "import json,socket,sys,urllib.request; p=int(sys.argv[1]); s=socket.socket(); busy=(s.connect_ex(('127.0.0.1',p))==0); s.close(); eg=False; (lambda: None)(); sys.exit(0 if not busy else (2 if 'Edge ANPR' in urllib.request.urlopen(f'http://127.0.0.1:{p}/health',timeout=1.5).read().decode('utf-8','ignore') else 1))" %ANPR_PORT% >nul 2>&1
if %errorlevel%==2 (
    echo [INFO] EdgeGate ANPR is already running on port %ANPR_PORT%. Opening Console...
    start http://127.0.0.1:%ANPR_PORT%
    exit /b 0
)
if %errorlevel%==1 (
    echo [WARN] Port %ANPR_PORT% is currently used by another program!
    set /p ANPR_PORT="Enter a free port number to assign to EdgeGate (e.g. 19000): "
)

echo [3/3] Opening EdgeGate Console at http://127.0.0.1:%ANPR_PORT% ...
start "" cmd /c "timeout /t 3 >nul && start http://127.0.0.1:%ANPR_PORT%"

pushd "%BACKEND_DIR%"
:restart_loop
"%PYTHON_EXE%" -m uvicorn app.main:app --host 0.0.0.0 --port %ANPR_PORT%
if %errorlevel%==42 (
    echo [MAINTENANCE] Scheduled fresh restart triggered; clearing caches and relaunching...
    timeout /t 1 >nul
    goto restart_loop
)
popd
