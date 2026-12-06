# Elevation is explicit. Never run user-installed Python as administrator here.
param(
    [Parameter(Mandatory=$true)][string]$Archive,
    [Parameter(Mandatory=$true)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Release,
    [Parameter(Mandatory=$true)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Target
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'SoundLive-NDI-Emetteur'
$stage = $null
try {
    if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Autorisation administrateur requise.' }
    if ($PSScriptRoot -ne $root -or ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Installation agent invalide.' }
    $keygen = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh-keygen.exe'
    if (-not (Test-Path -LiteralPath $keygen -PathType Leaf)) { throw 'Client OpenSSH Windows requis pour verifier la publication.' }
    $stage = Join-Path $root ('.agent-update-' + [Guid]::NewGuid().ToString('N'))
    [void](New-Item -ItemType Directory -Path $stage)
    $zip = Join-Path $stage 'SoundLive-NDI.zip'
    $sig = Join-Path $stage 'SoundLive-NDI.zip.sig'
    $sources = @($Archive,($Archive+'.sig'))
    $destinations = @($zip,$sig)
    $limits = @(67108864,16384)
    for ($i=0;$i -lt 2;$i++) {
        $item = Get-Item -LiteralPath $sources[$i]
        if ($item.PSIsContainer -or $item.Length -gt $limits[$i] -or $item.Length -le 0) { throw 'Archive invalide.' }
        $inputStream = [IO.File]::Open($sources[$i],[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
        try {
            if ($inputStream.Length -gt $limits[$i]) { throw 'Archive trop volumineuse.' }
            $outputStream = [IO.File]::Create($destinations[$i])
            try { $inputStream.CopyTo($outputStream) } finally { $outputStream.Dispose() }
        } finally { $inputStream.Dispose() }
    }
    $signers = Join-Path $stage 'signers'
    [IO.File]::WriteAllText($signers,("publication ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBG1cUgElZaDG/D0sEuXIhl1EaONYhPrl4N4sKHN5CZg"+[char]10),[Text.Encoding]::ASCII)
    $manifest = Join-Path $stage 'manifest'
    [IO.File]::WriteAllText($manifest,('SoundLive-NDI.zip '+(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()),[Text.Encoding]::ASCII)
    # File-based stdin preserves the exact signed bytes, without a trailing newline.
    $verify = Start-Process -FilePath $keygen -ArgumentList ('-Y verify -f "{0}" -I publication -n soundlive-release -s "{1}"' -f $signers,$sig) -RedirectStandardInput $manifest -NoNewWindow -Wait -PassThru
    if ($verify.ExitCode -ne 0) { throw 'Signature de publication refusee.' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $files = @('agent-emetteur.py','agent_update.py','commun.py','diagnostic.py','versions_regie.py','mise_a_jour.py','agent-tray.ps1','agent-update-windows.ps1')
    $archiveObj = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        if ($archiveObj.Entries.Count -gt 100 -or ($archiveObj.Entries | Measure-Object -Property Length -Sum).Sum -gt 67108864) { throw 'Archive trop volumineuse.' }
        foreach ($name in ($files+@('tableau.py'))) {
            $entries = @($archiveObj.Entries | Where-Object { $_.FullName -ceq ('SoundLive-NDI/'+$name) })
            if ($entries.Count -ne 1) { throw "Fichier absent ou duplique : $name" }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entries[0],(Join-Path $stage $name),$false)
        }
    } finally { $archiveObj.Dispose() }
    $currentText = [IO.File]::ReadAllText((Join-Path $root 'agent-emetteur.py'))
    $nextText = [IO.File]::ReadAllText((Join-Path $stage 'agent-emetteur.py'))
    $tableText = [IO.File]::ReadAllText((Join-Path $stage 'tableau.py'))
    $pattern = '(?m)^VERSION = "(\d+\.\d+\.\d+)"\s*$'
    $current = [regex]::Match($currentText,$pattern)
    $next = [regex]::Match($nextText,$pattern)
    $table = [regex]::Match($tableText,'(?m)^SOFTWARE_VERSION = "(\d+\.\d+\.\d+)"\s*$')
    if (-not $current.Success -or -not $next.Success -or -not $table.Success -or $next.Groups[1].Value -ne $Target -or $table.Groups[1].Value -ne $Release -or ([version]$Target) -le ([version]$current.Groups[1].Value)) { throw 'Version de publication invalide.' }
    $backup = Join-Path $stage 'backup'
    [void](New-Item -ItemType Directory -Path $backup)
    foreach ($name in $files) {
        $dest = Join-Path $root $name
        $item = Get-Item -LiteralPath $dest
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Fichier agent invalide : $name" }
    }
    $applied = @()
    try {
        foreach ($name in $files) {
            [IO.File]::Replace((Join-Path $stage $name),(Join-Path $root $name),(Join-Path $backup $name))
            $applied += $name
        }
    } catch {
        [array]::Reverse($applied)
        foreach ($name in $applied) {
            [IO.File]::Replace((Join-Path $backup $name),(Join-Path $root $name),$null)
        }
        throw
    }
    Write-Host 'Publication signee installee.'
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if ($stage -and (Test-Path -LiteralPath $stage)) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
}
