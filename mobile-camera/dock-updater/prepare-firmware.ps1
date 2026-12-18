param(
    [Parameter(Mandatory)]
    [string]$FirmwareRepo,
    [string]$ArduinoCli = 'arduino-cli'
)

$ErrorActionPreference = 'Stop'
$expectedCommit = '2148169546f18c40bf89d52deeaa3f9f976dbcf7'
$actualCommit = git -C $FirmwareRepo rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $actualCommit -ne $expectedCommit) {
    throw "Le dépôt firmware doit être sur le commit $expectedCommit."
}
$changes = git -C $FirmwareRepo status --porcelain -- arduino/dock_s21fe
if ($LASTEXITCODE -ne 0 -or $changes) {
    throw 'Le dossier du sketch contient des modifications locales.'
}

$build = New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot 'build/firmware')
$assets = New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot 'app/src/main/assets')
& $ArduinoCli compile --fqbn 'esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,FlashSize=4M,PartitionScheme=default' --output-dir $build.FullName (Join-Path $FirmwareRepo 'arduino/dock_s21fe')
if ($LASTEXITCODE -ne 0) { throw 'Échec de la compilation ESP32.' }

$binary = Join-Path $build.FullName 'dock_s21fe.ino.bin'
Copy-Item -LiteralPath $binary -Destination $assets.FullName
(Get-FileHash -LiteralPath $binary -Algorithm MD5).Hash.ToLowerInvariant() |
    Set-Content -Encoding Ascii -LiteralPath (Join-Path $assets.FullName 'firmware.md5')
