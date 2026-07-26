; POE1 Sentinel - Inno Setup Installer Script
; Bundles the app + Tesseract OCR engine for the OCR fallback mode.
; Shader Reveal (.NET/LibGGPK3) ships inside the single-file exe (libggpk DLLs
; are bundled). Shader Reveal additionally needs the .NET runtime on the target
; PC; without it that one feature degrades gracefully.

#define MyAppName "POE1 Sentinel"
#define MyAppVersion "1.0.1"
#define MyAppPublisher "Ace047"
#define MyAppExeName "POE1Sentinel.exe"

[Setup]
AppId={{D9F4E3C6-5A78-6F01-1CDE-3344556677CC}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=..\dist
OutputBaseFilename=POE1Sentinel_Setup_v{#MyAppVersion}
SetupIconFile=..\POE1-Sentinel-Icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Main executable (single-file build, no _internal folder needed)
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

; Tesseract OCR engine (bundled for OCR fallback mode)
#ifexist SourcePath + "..\tesseract-portable\tesseract.exe"
Source: "..\tesseract-portable\*"; DestDir: "{app}\tesseract"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

; Readme
Source: "RELEASE_README.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion isreadme

; Icon
Source: "..\POE1-Sentinel-Icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\POE1-Sentinel-Icon.ico"
Name: "{group}\README"; Filename: "{app}\README.txt"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\POE1-Sentinel-Icon.ico"; Tasks: desktopicon

[Run]
; Use shellexec to trigger UAC elevation prompt (app requires admin for memory reading)
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent shellexec
