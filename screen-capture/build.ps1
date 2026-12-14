param([string]$Sdk = $env:NDI_SDK_DIR)
$ErrorActionPreference = 'Stop'
if (-not $Sdk) { throw 'Set NDI_SDK_DIR to the installed NDI SDK directory.' }
$root = $PSScriptRoot
cmake -S $root -B "$root/build" -A x64 "-DNDI_SDK=$Sdk"
if ($LASTEXITCODE) { throw 'CMake configure failed' }
cmake --build "$root/build" --config Release
if ($LASTEXITCODE) { throw 'Build failed' }
Write-Host "Executable: $root/build/Release/SoundLiveCapture.exe"
