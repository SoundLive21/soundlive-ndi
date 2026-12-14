param([string]$Sdk=$env:NDI_SDK_DIR,[string]$Inno="${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe")
$ErrorActionPreference='Stop'
& "$PSScriptRoot\build.ps1" -Sdk $Sdk
if (!(Test-Path -LiteralPath $Inno)) { throw 'Inno Setup 6 absent : installer Inno Setup ou préciser -Inno.' }
& $Inno "$PSScriptRoot\installer.iss"
if ($LASTEXITCODE) { throw 'Échec création installateur' }
Write-Host "$PSScriptRoot\dist\SoundLiveCapture-Setup.exe"
