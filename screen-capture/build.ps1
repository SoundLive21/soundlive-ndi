param([string]$Sdk = $env:NDI_SDK_DIR)
$ErrorActionPreference = 'Stop'
if (-not $Sdk) { throw 'Set NDI_SDK_DIR to the installed NDI SDK directory.' }
$root = $PSScriptRoot
$logo = Join-Path (Split-Path $root -Parent) 'logo-soundlive.txt'
$png = [Convert]::FromBase64String((Get-Content -LiteralPath $logo -Raw).Trim())
if ($png.Length -lt 24) { throw 'Invalid SoundLive logo.' }
$width = [int]$png[19] + 256*[int]$png[18] + 65536*[int]$png[17] + 16777216*[int]$png[16]
$height = [int]$png[23] + 256*[int]$png[22] + 65536*[int]$png[21] + 16777216*[int]$png[20]
if ($width -lt 1 -or $width -gt 256 -or $height -lt 1 -or $height -gt 256) { throw 'Unsupported icon size.' }
$icon = New-Object System.IO.MemoryStream
$writer = New-Object System.IO.BinaryWriter($icon)
$writer.Write([uint16]0); $writer.Write([uint16]1); $writer.Write([uint16]1)
$writer.Write([byte]($width % 256)); $writer.Write([byte]($height % 256))
$writer.Write([byte]0); $writer.Write([byte]0); $writer.Write([uint16]1); $writer.Write([uint16]32)
$writer.Write([uint32]$png.Length); $writer.Write([uint32]22); $writer.Write([byte[]]$png)
$writer.Flush()
[IO.File]::WriteAllBytes((Join-Path $root 'soundlive.ico'), $icon.ToArray())
$writer.Dispose()
Set-Content -LiteralPath (Join-Path $root 'soundlive.rc') -Encoding Ascii -Value '101 ICON "soundlive.ico"'
cmake -S $root -B "$root/build" -G "Visual Studio 17 2022" -A x64 "-DNDI_SDK=$Sdk"
if ($LASTEXITCODE) { throw 'CMake configure failed' }
cmake --build "$root/build" --config Release
if ($LASTEXITCODE) { throw 'Build failed' }
Write-Host "Executable: $root/build/Release/SoundLiveCapture.exe"
