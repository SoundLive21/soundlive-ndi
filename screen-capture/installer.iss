#define AppName "SoundLive Capture"
#define AppVersion "0.2"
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
CloseApplications=yes
[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
[Files]
Source: "build\Release\SoundLiveCapture.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\SoundLive Capture"; Filename: "{app}\SoundLiveCapture.exe"
Name: "{autodesktop}\SoundLive Capture"; Filename: "{app}\SoundLiveCapture.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le bureau"; Flags: unchecked
[Run]
Filename: "{app}\SoundLiveCapture.exe"; Description: "Ouvrir SoundLive Capture"; Flags: nowait postinstall skipifsilent
[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "SoundLiveCapture"; Flags: uninsdeletevalue
[Code]
function InitializeSetup(): Boolean;
var Runtime: String;
begin
  Runtime := ExpandConstant('{pf64}\NDI\NDI 6 Runtime\v6\Processing.NDI.Lib.x64.dll');
  Result := True;
  if not FileExists(Runtime) then
    MsgBox('Le runtime NDI 6 x64 doit être installé séparément. Vérifiez sa présence avant de lancer SoundLive Capture.', mbInformation, MB_OK);
end;
