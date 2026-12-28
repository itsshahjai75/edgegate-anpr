@echo off
setlocal

set "ROOT_DIR=%~dp0.."
set "BACKEND_DIR=%ROOT_DIR%\backend"
set "WEB_DIR=%ROOT_DIR%\web"
set "DESKTOP_DIR=%ROOT_DIR%\desktop"

echo === Building EdgeGate ANPR Windows 1-Click Client Installer ===

echo [0/4] Synchronizing central VERSION.json across all components...
"%BACKEND_DIR%\.venv\Scripts\python.exe" "%ROOT_DIR%\tools\sync_version.py"
if errorlevel 1 exit /b 1

echo [1/4] Building React Web Admin Panel...
pushd "%WEB_DIR%"
call npm.cmd install
call npm.cmd run build
if errorlevel 1 exit /b 1
popd

echo [2/4] Compiling core IP modules (Cython native binary if compiler present)...
"%BACKEND_DIR%\.venv\Scripts\python.exe" "%DESKTOP_DIR%\compile_ip.py"

echo [3/4] Bundling EdgeGateANPR.exe via PyInstaller...
pushd "%DESKTOP_DIR%"
"%BACKEND_DIR%\.venv\Scripts\pyinstaller.exe" --noconfirm --clean edgegate.spec
if errorlevel 1 exit /b 1
copy /y "Setup.bat" "dist\EdgeGateANPR\Setup.bat" >nul
copy /y "Uninstall.bat" "dist\EdgeGateANPR\Uninstall.bat" >nul
if exist "dist\EdgeGateANPR\Install-EdgeGate-Desktop.bat" del /f /q "dist\EdgeGateANPR\Install-EdgeGate-Desktop.bat" >nul
if exist "dist\EdgeGateANPR\Uninstall-EdgeGate-Desktop.bat" del /f /q "dist\EdgeGateANPR\Uninstall-EdgeGate-Desktop.bat" >nul
if exist "dist\EdgeGateANPR\EdgeGate-Port-Info.txt" del /f /q "dist\EdgeGateANPR\EdgeGate-Port-Info.txt" >nul
if exist "dist_latest" rmdir /S /Q "dist_latest"

echo [4/4] Building Setup.exe via Inno Setup (if installed)...
where iscc >nul 2>&1
if errorlevel 1 (
    echo Single clean client bundle ready in desktop\dist\EdgeGateANPR\
) else (
    iscc installer.iss
    echo Installer ready: desktop\dist_installer\Setup.exe
)
popd
