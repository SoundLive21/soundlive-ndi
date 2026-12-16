param([string]$Sdk = $env:NDI_SDK_DIR)
$ErrorActionPreference = 'Stop'
if (-not $Sdk) { throw 'Set NDI_SDK_DIR to the installed NDI SDK directory.' }
$root = $PSScriptRoot
cmake -S $root -B "$root/build" -G "Visual Studio 17 2022" -A x64 "-DNDI_SDK=$Sdk"
if ($LASTEXITCODE) { throw 'CMake configure failed' }
cmake --build "$root/build" --config Release
if ($LASTEXITCODE) { throw 'Build failed' }
Write-Host "Executable: $root/build/Release/SoundLiveCapture.exe"
