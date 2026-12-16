#define AppName "SoundLive Capture"
#define AppVersion "0.3.1"
[Setup]
AppId=SoundLiveCapture
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=SoundLive
DefaultDirName={localappdata}\Programs\SoundLive Capture
DefaultGroupName=SoundLive
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=SoundLiveCapture-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=soundlive.ico
UninstallDisplayIcon={app}\SoundLiveCapture.exe
CloseApplications=yes
[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
[Files]
Source: "build\Release\SoundLiveCapture.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "build\Release\Processing.NDI.Lib.x64.dll"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\SoundLive Capture"; Filename: "{app}\SoundLiveCapture.exe"
Name: "{autodesktop}\SoundLive Capture"; Filename: "{app}\SoundLiveCapture.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le bureau"; Flags: unchecked
[Run]
Filename: "{app}\SoundLiveCapture.exe"; Description: "Ouvrir SoundLive Capture"; Flags: nowait postinstall skipifsilent
[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "SoundLiveCapture"; Flags: uninsdeletevalue
