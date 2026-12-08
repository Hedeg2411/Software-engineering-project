; Inno Setup script for MaleMail.
; 1. Build the app outside OneDrive (OneDrive locks build folders):
;      pyinstaller malemail.spec --noconfirm --workpath "%TEMP%\malemail-work" --distpath "%USERPROFILE%\MaleMail-build"
; 2. Build the installer:
;      ISCC installer\malemail.iss
;
; When config\credentials.json and config\microsoft_client.json exist, the installer
; includes them so the tester has nothing to set up. Those are OAuth client secrets
; (NFR-06): share such a setup file privately only, never publicly or in git.
; In CI the files do not exist, so the CI installer is built without them:
;      ISCC /DDistDir=..\dist\MaleMail /DOutDir=Output installer\malemail.iss

#define AppName "MaleMail"
#define AppVersion "1.0.0"
#ifndef DistDir
  #define DistDir GetEnv("USERPROFILE") + "\MaleMail-build\MaleMail"
#endif
#ifndef OutDir
  #define OutDir GetEnv("USERPROFILE") + "\MaleMail-build\installer"
#endif

[Setup]
AppId={{6C1E6B5A-3D7A-4F0E-9B8E-4D5A2C1F7E10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=MaleMail team
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir={#OutDir}
OutputBaseFilename=MaleMail-Setup-{#AppVersion}
SetupIconFile=..\malemail\resources\logo.ico
UninstallDisplayIcon={app}\MaleMail.exe
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; Login files: the app looks for <exe folder>\config first.
Source: "..\config\credentials.json"; DestDir: "{app}\config"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\config\microsoft_client.json"; DestDir: "{app}\config"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\MaleMail.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\MaleMail.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\MaleMail.exe"; Description: "Start MaleMail"; Flags: nowait postinstall skipifsilent
