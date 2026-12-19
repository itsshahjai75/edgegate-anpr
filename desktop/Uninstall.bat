@echo off
setlocal
set "INSTALL_DIR=%LOCALAPPDATA%\Programs\EdgeGateANPR"
set "PF_DIR=%ProgramFiles%\EdgeGateANPR"

echo === Uninstalling EdgeGate ANPR (System Installation Only) ===
echo [1/4] Stopping 24x7 background processes...
taskkill /F /IM EdgeGateANPR.exe >nul 2>&1
taskkill /F /IM cloudflared.exe >nul 2>&1

echo [2/4] Removing 24x7 Scheduled Task, Startup, and Windows Apps Registry entries...
schtasks /Delete /TN "EdgeGateANPR24x7" /F >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "EdgeGateANPR" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\EdgeGateANPR" /f >nul 2>&1

echo [3/4] Removing Desktop and Start Menu shortcuts...
del /F /Q "%USERPROFILE%\Desktop\EdgeGate ANPR.lnk" >nul 2>&1
del /F /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\EdgeGate ANPR.lnk" >nul 2>&1
rmdir /S /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\EdgeGate ANPR" >nul 2>&1

echo [4/4] Permanently deleting local database, snapshots, caches, and system program files...
if exist "%LOCALAPPDATA%\EdgeGateANPR" (
    rmdir /S /Q "%LOCALAPPDATA%\EdgeGateANPR" >nul 2>&1
)

rem NEVER delete the current script directory (%~dp0) if run from a USB pendrive or external folder.
rem Only remove the installed system program directory.
if exist "%INSTALL_DIR%" (
    start "" /min cmd /c "ping 127.0.0.1 -n 3 >nul & rmdir /S /Q ""%INSTALL_DIR%"""
)
if exist "%PF_DIR%" (
    start "" /min cmd /c "ping 127.0.0.1 -n 3 >nul & rmdir /S /Q ""%PF_DIR%"""
)

echo EdgeGate ANPR has been uninstalled from this PC. External/pendrive setup files were not touched.
exit /b 0
