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
$python = (Get-Command python.exe -ErrorAction Stop).Source
if ($python -like '*WindowsApps*' -or $python -like "$env:USERPROFILE*") { throw 'Installe Python 3 pour tous les utilisateurs avant de lancer cet installateur.' }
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
