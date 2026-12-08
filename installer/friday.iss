; Inno Setup script for F.R.I.D.A.Y.
; Compile with:  ISCC.exe installer\friday.iss   (after build\build_exe.bat)
; Installs per user by default, so no administrator prompt is needed.

#define MyAppName "F.R.I.D.A.Y."
#define MyAppVersion "1.0.6"
#define MyAppPublisher "Friday"
#define MyAppExeName "Friday.exe"

[Setup]
AppId={{C0A6C6CE-9F3B-4B57-9C2F-5D6A0F5B7E11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Friday
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename=FRIDAY-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#MyAppExeName}
LicenseFile=..\THIRD-PARTY-LICENSES.md

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start Friday when I sign in"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\Friday\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\licenses\PIPER-COPYING.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion

[Icons]
Name: "{group}\F.R.I.D.A.Y."; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\F.R.I.D.A.Y."; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\F.R.I.D.A.Y."; Filename: "{app}\{#MyAppExeName}"; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Start Friday"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Remove only files Friday itself created inside its own install folder.
Type: filesandordirs; Name: "{app}\logs"
