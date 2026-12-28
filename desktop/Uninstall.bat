@echo off
setlocal
set "INSTALL_DIR=%LOCALAPPDATA%\Programs\EdgeGateANPR"
set "PF_DIR=%ProgramFiles%\EdgeGateANPR"
set "PURGE_FLAG="

echo === Uninstalling EdgeGate ANPR (Program Files Only — Preserves Data by Default) ===
echo [1/4] Stopping 24x7 background processes...
taskkill /F /IM EdgeGateANPR.exe /T >nul 2>&1
taskkill /F /IM cloudflared.exe /T >nul 2>&1
timeout /t 2 /nobreak >nul

echo [2/4] Removing 24x7 Scheduled Task, Startup, and Windows Apps Registry entries...
schtasks /Delete /TN "EdgeGateANPR24x7" /F >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "EdgeGateANPR" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\EdgeGateANPR" /f >nul 2>&1

echo [3/4] Removing Desktop and Start Menu shortcuts...
del /F /Q "%USERPROFILE%\Desktop\EdgeGate ANPR.lnk" >nul 2>&1
del /F /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\EdgeGate ANPR.lnk" >nul 2>&1
rmdir /S /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\EdgeGate ANPR" >nul 2>&1

echo [4/4] Checking whether to preserve database, cameras, vehicles ^& snapshots...
if exist "%LOCALAPPDATA%\EdgeGateANPR" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Add-Type -AssemblyName System.Windows.Forms; $r = [System.Windows.Forms.MessageBox]::Show('EdgeGate ANPR program files are being removed.' + [Environment]::NewLine + [Environment]::NewLine + 'Do you ALSO want to PERMANENTLY DELETE your database, cameras, vehicles, scans, and license?' + [Environment]::NewLine + [Environment]::NewLine + 'Click NO (Recommended) to KEEP all site data safe for future upgrades/reinstalls.', 'EdgeGate ANPR - Keep Existing Site Data?', [System.Windows.Forms.MessageBoxButtons]::YesNo, [System.Windows.Forms.MessageBoxIcon]::Question, [System.Windows.Forms.MessageBoxDefaultButton]::Button2); if ($r -eq 'Yes') { exit 10 } else { exit 0 }"
    if errorlevel 10 (
        echo Permanently deleting %LOCALAPPDATA%\EdgeGateANPR ...
        rmdir /S /Q "%LOCALAPPDATA%\EdgeGateANPR" >nul 2>&1
    ) else (
        echo Site data safely preserved in "%LOCALAPPDATA%\EdgeGateANPR".
    )
)

rem NEVER delete the current script directory (%~dp0) if run from a USB pendrive or external folder.
rem Only remove the installed system program directories.
if exist "%INSTALL_DIR%" (
    start "" /min cmd /c "ping 127.0.0.1 -n 3 >nul & rmdir /S /Q ""%INSTALL_DIR%"""
)
if exist "%PF_DIR%" (
    start "" /min cmd /c "ping 127.0.0.1 -n 3 >nul & rmdir /S /Q ""%PF_DIR%"""
)

echo EdgeGate ANPR program files uninstalled cleanly.
exit /b 0
