; Inno Setup 6 Script -> Produces 1-Click Client Installer: EdgeGate-ANPR-Setup.exe
[Setup]
AppId={{8E4C7A92-5F14-4C93-9B2D-EDGEGATEANPR1}
AppName=EdgeGate ANPR & Boom Barrier
AppVersion=2.1.10
AppPublisher=EdgeGate Security Systems
UninstallDisplayName=EdgeGate ANPR & Boom Barrier
UninstallDisplayIcon={app}\EdgeGateANPR.exe
DefaultDirName={localappdata}\Programs\EdgeGateANPR
DefaultGroupName=EdgeGate ANPR
OutputDir=dist_installer
OutputBaseFilename=Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startupicon"; Description: "Run EdgeGate ANPR 24x7 in background when Windows starts"; GroupDescription: "24x7 Security Service"; Flags: checkedonce

[Files]
Source: "dist\EdgeGateANPR\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\EdgeGate ANPR Console"; Filename: "{app}\EdgeGateANPR.exe"
Name: "{group}\Uninstall EdgeGate ANPR"; Filename: "{uninstallexe}"
Name: "{autodesktop}\EdgeGate ANPR"; Filename: "{app}\EdgeGateANPR.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "EdgeGateANPR"; ValueData: """{app}\EdgeGateANPR.exe"" --headless-server --no-prompt"; Flags: uninsdeletevalue; Tasks: startupicon

[Run]
Filename: "taskkill"; Parameters: "/F /IM EdgeGateANPR.exe /T"; Flags: runhidden waituntilterminated
Filename: "taskkill"; Parameters: "/F /IM cloudflared.exe /T"; Flags: runhidden waituntilterminated
Filename: "{app}\EdgeGateANPR.exe"; Parameters: "--upgrade-check --no-prompt"; Flags: runhidden waituntilterminated
Filename: "{app}\EdgeGateANPR.exe"; Parameters: "--install-windows --no-prompt"; Flags: runhidden waituntilterminated
Filename: "{app}\EdgeGateANPR.exe"; Description: "Launch EdgeGate ANPR Setup & Dashboard"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM EdgeGateANPR.exe /T"; Flags: runhidden
Filename: "taskkill"; Parameters: "/F /IM cloudflared.exe /T"; Flags: runhidden
Filename: "schtasks"; Parameters: "/Delete /TN EdgeGateANPR24x7 /F"; Flags: runhidden

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
