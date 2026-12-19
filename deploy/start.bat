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

for /f %%P in ('"%PYTHON_EXE%" -c "import socket,sys; p=int(sys.argv[1]); s=socket.socket(); print(p if s.connect_ex(('127.0.0.1',p))!=0 else p+1)" %ANPR_PORT%') do set "ASSIGNED_PORT=%%P"
if not "%ASSIGNED_PORT%"=="%ANPR_PORT%" (
    echo [WARN] Port %ANPR_PORT% is already in use by another app! Reassigning EdgeGate to port %ASSIGNED_PORT%.
    set "ANPR_PORT=%ASSIGNED_PORT%"
)

echo [3/3] Opening EdgeGate Console at http://127.0.0.1:%ANPR_PORT% ...
start "" cmd /c "timeout /t 3 >nul && start http://127.0.0.1:%ANPR_PORT%"

pushd "%BACKEND_DIR%"
"%PYTHON_EXE%" -m uvicorn app.main:app --host 0.0.0.0 --port %ANPR_PORT%
popd
