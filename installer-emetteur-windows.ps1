param([switch]$Desinstaller)
$ErrorActionPreference = 'Stop'
$name = 'SoundLive-NDI-Emetteur'
$dir = Join-Path $env:ProgramData $name
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Lance PowerShell en administrateur.' }
if ($Desinstaller) {
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    if (Test-Path $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
    return
}
# SYSTEM must never execute an interpreter from a user-writable directory.
function Find-MachinePython {
    $roots = @('HKLM:\Software\Python\PythonCore')
    foreach ($root in $roots) {
        foreach ($key in (Get-ChildItem -Path $root -ErrorAction SilentlyContinue | Sort-Object PSChildName -Descending)) {
            $entry = Get-Item -Path ($key.PSPath + '\InstallPath') -ErrorAction SilentlyContinue
            if (-not $entry) { continue }
            $folder = $entry.GetValue('')
            if (-not $folder) { continue }
            $candidate = Join-Path $folder 'python.exe'
            $programFiles = [IO.Path]::GetFullPath($env:ProgramFiles).TrimEnd('\') + '\'
            if (-not ([IO.Path]::GetFullPath($candidate).StartsWith($programFiles,[StringComparison]::OrdinalIgnoreCase))) { continue }
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                & $candidate -I -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'
                if ($LASTEXITCODE -eq 0) { return $candidate }
            }
        }
    }
    return $null
}
$python = Find-MachinePython
if (-not $python) {
    Write-Host 'Installation automatique de Python pour tous les utilisateurs...'
    $version = '3.13.17'
    $expected = '5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190'
    $download = Join-Path $env:TEMP ('soundlive-python-' + [Guid]::NewGuid().ToString('N') + '.exe')
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$version/python-$version-amd64.exe" -OutFile $download
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $expected) { throw 'Le controle SHA-256 de Python a echoue.' }
        $target = Join-Path $env:ProgramFiles 'SoundLive-Python313'
        $flags = '/quiet /norestart InstallAllUsers=1 Include_launcher=0 PrependPath=0 Include_tcltk=0 Include_pip=0 Include_test=0 Include_doc=0 TargetDir="{0}"' -f $target
        $result = Start-Process -FilePath $download -ArgumentList $flags -Wait -PassThru
        if ($result.ExitCode -notin @(0,3010)) { throw "Installation Python impossible (code $($result.ExitCode))." }
        $python = Find-MachinePython
        if (-not $python) { throw 'Python systeme introuvable apres installation.' }
    } finally { Remove-Item -LiteralPath $download -Force -ErrorAction SilentlyContinue }
}
Write-Host "Python systeme : $python"
$server = Read-Host 'Adresse HTTP de la regie (ex. http://192.168.56.1:8765)'
$hostname = Read-Host 'Nom du PC emetteur annonce par NDI'
$secure = Read-Host 'Jeton individuel de la regie' -AsSecureString
$token = [Net.NetworkCredential]::new('', $secure).Password
if ($token -cnotmatch '^[0-9a-f]{64}$') { throw 'Jeton invalide.' }
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $dir -Force | Out-Null
& icacls.exe $dir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Impossible de proteger le dossier.' }
Copy-Item (Join-Path $PSScriptRoot 'agent-emetteur.py'),(Join-Path $PSScriptRoot 'diagnostic.py') -Destination $dir -Force
@{server=$server;host=$hostname;token=$token} | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 (Join-Path $dir 'config.json')
$token = $null
$action = New-ScheduledTaskAction -Execute $python -Argument ('"{0}" --config "{1}"' -f (Join-Path $dir 'agent-emetteur.py'),(Join-Path $dir 'config.json')) -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host 'Agent installe. Verifie son etat dans le monitoring NDI.'
