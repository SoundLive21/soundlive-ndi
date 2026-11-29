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
$server = Read-Host 'Adresse HTTP de la regie (ex. http://192.168.56.1:8765)'
$hostname = Read-Host 'Nom du PC emetteur annonce par NDI'
$secure = Read-Host 'Jeton individuel de la regie' -AsSecureString
$token = [Net.NetworkCredential]::new('', $secure).Password
if ($token -cnotmatch '^[0-9a-f]{64}$') { throw 'Jeton invalide.' }
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $dir -Force | Out-Null
& icacls.exe $dir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Impossible de proteger le dossier.' }
# Dedicated runtime: no MSI, registry or PATH changes.
$version = '3.13.17'
$expected = '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'
$runtime = Join-Path $dir 'python'
$stage = Join-Path $dir ('runtime-' + [Guid]::NewGuid().ToString('N'))
$download = Join-Path $stage 'python.zip'
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    Write-Host 'Telechargement de Python autonome pour l agent...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$version/python-$version-embed-amd64.zip" -OutFile $download
    if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $expected) { throw 'Le controle SHA-256 de Python a echoue.' }
    $extracted = Join-Path $stage 'runtime'
    Expand-Archive -LiteralPath $download -DestinationPath $extracted
    @('python313.zip','.','..') | Set-Content -Encoding ASCII (Join-Path $extracted 'python313._pth')
    & (Join-Path $extracted 'python.exe') -c 'import ctypes, ssl, urllib.request, subprocess, json, platform; print("Python OK")'
    if ($LASTEXITCODE -ne 0) { throw 'Le Python autonome ne fonctionne pas.' }
    if (Test-Path $runtime) { Remove-Item -LiteralPath $runtime -Recurse -Force }
    Move-Item -LiteralPath $extracted -Destination $runtime
} finally { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
$python = Join-Path $runtime 'python.exe'
Copy-Item (Join-Path $PSScriptRoot 'agent-emetteur.py'),(Join-Path $PSScriptRoot 'diagnostic.py') -Destination $dir -Force
@{server=$server;host=$hostname;token=$token} | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 (Join-Path $dir 'config.json')
$token = $null
& $python -c 'import diagnostic; print("Diagnostic OK")'
if ($LASTEXITCODE -ne 0) { throw 'Impossible de charger les diagnostics.' }
$action = New-ScheduledTaskAction -Execute $python -Argument ('"{0}" --config "{1}"' -f (Join-Path $dir 'agent-emetteur.py'),(Join-Path $dir 'config.json')) -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host 'Agent installe. Verifie son etat dans le monitoring NDI.'
