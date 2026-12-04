; Inno Setup script for MaleMail. Build after PyInstaller: ISCC installer\malemail.iss

#define AppName "MaleMail"
#define AppVersion "1.0.0"

[Setup]
AppId={{6C1E6B5A-3D7A-4F0E-9B8E-4D5A2C1F7E10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=MaleMail team
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=Output
OutputBaseFilename=MaleMail-Setup-{#AppVersion}
SetupIconFile=..\malemail\resources\logo.ico
UninstallDisplayIcon={app}\MaleMail.exe
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest

[Files]
Source: "..\dist\MaleMail\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\MaleMail.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\MaleMail.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\MaleMail.exe"; Description: "Start MaleMail"; Flags: nowait postinstall skipifsilent
