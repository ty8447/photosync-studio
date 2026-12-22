#define AppVersion "3.4.2"
[Setup]
AppId={{7C1B0C0E-5B0B-4C55-9D0B-6A6E1B7F2A31}
AppName=PhotoSync Studio
AppVersion={#AppVersion}
AppPublisher=ty8447
DefaultDirName={autopf}\PhotoSync Studio
DefaultGroupName=PhotoSync Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist\installer
OutputBaseFilename=PhotoSyncStudio-Setup-{#AppVersion}
SetupIconFile=photosync.ico
UninstallDisplayIcon={app}\PhotoSyncStudio.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a &desktop shortcut"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\PhotoSyncStudio\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\PhotoSync Studio"; Filename: "{app}\PhotoSyncStudio.exe"
Name: "{autodesktop}\PhotoSync Studio"; Filename: "{app}\PhotoSyncStudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PhotoSyncStudio.exe"; Description: "Open PhotoSync Studio"; Flags: nowait postinstall skipifsilent
; After an in-app update (a silent install) the app reopens by itself.
Filename: "{app}\PhotoSyncStudio.exe"; Flags: nowait; Check: WizardSilent
