param(
    [string]$ObsRoot = (Join-Path $env:ProgramFiles "obs-studio"),
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
if (Get-Process obs64 -ErrorAction SilentlyContinue) {
    throw "Fermez OBS avant d'installer ou désinstaller le module."
}
$source = Join-Path $PSScriptRoot 'soundlive-ndi-multiview\bin\64bit\soundlive-ndi-multiview.dll'
$targetDir = Join-Path $ObsRoot 'obs-plugins\64bit'
$target = Join-Path $targetDir 'soundlive-ndi-multiview.dll'
if (-not (Test-Path (Join-Path $ObsRoot 'bin\64bit\obs64.exe'))) {
    throw "OBS x64 introuvable. Précisez le bon dossier avec -ObsRoot."
}
if ($Uninstall) {
    if (Test-Path $target) { Remove-Item -LiteralPath $target }
    Write-Host "SoundLive NDI Multiview désinstallé. Les scènes OBS n'ont pas été modifiées."
    exit 0
}
if (-not (Test-Path -LiteralPath $source)) {
    throw "DLL absente. Décompressez l'artefact GitHub complet et relancez ce script."
}
if (-not (Test-Path -LiteralPath $targetDir)) {
    throw "Dossier de plugins OBS introuvable : $targetDir"
}
Copy-Item -LiteralPath $source -Destination $target -Force
Write-Host "SoundLive NDI Multiview installé. Ouvrez OBS > Outils > SoundLive NDI Multiview."
