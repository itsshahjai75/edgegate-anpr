@echo off
setlocal
set "SRC_DIR=%~dp0"
set "INSTALL_DIR=%LOCALAPPDATA%\Programs\EdgeGateANPR"
set "EXE_PATH=%INSTALL_DIR%\EdgeGateANPR.exe"

if not exist "%SRC_DIR%EdgeGateANPR.exe" (
    echo EdgeGateANPR.exe not found in %SRC_DIR%
    pause
    exit /b 1
)

echo === EdgeGate ANPR Unified Setup v2.1.10 (Desktop + Web Server + Mobile API) ===
echo Note: Existing database, cameras, vehicles, and license settings are safely preserved on upgrade.
echo [1/4] Checking for older EdgeGate installation ^& backing up existing data...
"%SRC_DIR%EdgeGateANPR.exe" --upgrade-check
if errorlevel 2 (
    echo Setup cancelled by user. No files or data were changed.
    exit /b 0
)
taskkill /F /IM EdgeGateANPR.exe /T >nul 2>&1
taskkill /F /IM cloudflared.exe /T >nul 2>&1
timeout /t 2 /nobreak >nul

echo [2/4] Installing EdgeGate system files into "%INSTALL_DIR%" (preserving site data in %LOCALAPPDATA%\EdgeGateANPR)...
if /I not "%SRC_DIR:~0,-1%"=="%INSTALL_DIR%" (
    mkdir "%INSTALL_DIR%" >nul 2>&1
    if exist "%INSTALL_DIR%\_internal" rmdir /S /Q "%INSTALL_DIR%\_internal" >nul 2>&1
    robocopy "%SRC_DIR%." "%INSTALL_DIR%" /E /NFL /NDL /NJH /NJS /NC /NS /NP >nul
)

echo [3/4] Registering in Windows Settings (Apps ^& Features) + 24x7 background service...
start /wait "" "%EXE_PATH%" --install-windows --no-prompt
if errorlevel 1 (
    echo Installation pre-check failed. Please review any port prompts.
    pause
    exit /b 1
)

echo [4/4] Creating Desktop ^& Start Menu shortcuts and starting EdgeGate ANPR...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $s1 = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\EdgeGate ANPR.lnk'); $s1.TargetPath = '%EXE_PATH%'; $s1.WorkingDirectory = '%INSTALL_DIR%'; $s1.Description = 'EdgeGate ANPR 24x7 Gate Console'; $s1.Save(); $sm = [Environment]::GetFolderPath('Programs') + '\EdgeGate ANPR'; New-Item -ItemType Directory -Force -Path $sm | Out-Null; $s2 = $ws.CreateShortcut($sm + '\EdgeGate ANPR.lnk'); $s2.TargetPath = '%EXE_PATH%'; $s2.WorkingDirectory = '%INSTALL_DIR%'; $s2.Save(); $s3 = $ws.CreateShortcut($sm + '\Uninstall.lnk'); $s3.TargetPath = '%INSTALL_DIR%\Uninstall.bat'; $s3.WorkingDirectory = '%INSTALL_DIR%'; $s3.Save()"

echo Done! EdgeGate ANPR (Desktop, Web ^& Mobile Server) is installed and running 24x7.
echo You may safely eject the setup pendrive now.
start "" "%EXE_PATH%"
