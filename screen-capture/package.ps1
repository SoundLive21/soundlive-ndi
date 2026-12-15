param(
 [string]$Sdk=$env:NDI_SDK_DIR,
 [string]$Inno,
 [string]$NdiDll
)
$ErrorActionPreference='Stop'
if (!$Sdk) { throw 'Set NDI_SDK_DIR to the NDI SDK directory.' }
if (!$Inno) {
 $candidates = @(
  (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
  (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
  (Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Inno Setup 6\ISCC.exe')
 )
 $Inno = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
 if (!$Inno) { $cmd=Get-Command ISCC.exe -ErrorAction SilentlyContinue; if ($cmd) { $Inno=$cmd.Source } }
}
if (!$Inno -or !(Test-Path -LiteralPath $Inno -PathType Leaf)) { throw 'Inno Setup 6 not found. Specify -Inno.' }
if (!$NdiDll) {
 $roots=@($Sdk,(Join-Path $env:ProgramFiles 'NDI')) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }
 $NdiDll=Get-ChildItem -LiteralPath $roots -Filter 'Processing.NDI.Lib.x64.dll' -File -Recurse -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName -First 1
}
if (!$NdiDll -or !(Test-Path -LiteralPath $NdiDll -PathType Leaf)) { throw 'NDI x64 DLL not found. Install NDI 6 SDK or specify -NdiDll.' }
if ((Split-Path $NdiDll -Leaf) -ne 'Processing.NDI.Lib.x64.dll') { throw 'Incorrect NDI DLL filename.' }
Write-Host "NDI library: $NdiDll"
Write-Host 'Package only the official redistributable NDI runtime DLL under its applicable license.'
& "$PSScriptRoot\build.ps1" -Sdk $Sdk
Copy-Item -LiteralPath $NdiDll -Destination "$PSScriptRoot\build\Release\Processing.NDI.Lib.x64.dll" -Force
& $Inno "$PSScriptRoot\installer.iss"
if ($LASTEXITCODE) { throw 'Installer creation failed.' }
Write-Host "$PSScriptRoot\dist\SoundLiveCapture-Setup.exe"
