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
do {
    $server = (Read-Host 'Adresse HTTP de la regie (ex. http://192.168.56.1:8765)').Trim()
    $uri = $null
    $validServer = [Uri]::TryCreate($server,[UriKind]::Absolute,[ref]$uri) -and $uri.Scheme -eq 'http' -and $uri.Host -and -not $uri.UserInfo -and $uri.AbsolutePath -eq '/' -and -not $uri.Query -and -not $uri.Fragment
    if (-not $validServer) { Write-Host 'Adresse HTTP invalide. Saisis une adresse complete avec le port de la regie.' -ForegroundColor Yellow }
} until ($validServer)
$server = $server.TrimEnd('/')
do {
    $hostname = (Read-Host "Nom du PC emetteur annonce par NDI [$env:COMPUTERNAME]").Trim()
    if (-not $hostname) { $hostname = $env:COMPUTERNAME }
} until ($hostname.Length -le 128 -and $hostname.Length -gt 0)
$secure = Read-Host 'Jeton individuel de la regie' -AsSecureString
$token = [Net.NetworkCredential]::new('', $secure).Password
if ($token -cnotmatch '^[0-9a-f]{64}$') { throw 'Jeton invalide.' }
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $dir -Force | Out-Null
& icacls.exe $dir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Impossible de proteger le dossier.' }
# Use the ordinary CPython installation under the desktop account, never
# execute user-writable Python as SYSTEM. The agent starts at user logon.
function Find-UserPython {
    $candidates = @((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'), (Join-Path $env:ProgramFiles 'Python313\python.exe'))
    foreach ($root in @('HKCU:\Software\Python\PythonCore','HKLM:\Software\Python\PythonCore')) {
        foreach ($key in (Get-ChildItem -LiteralPath $root -ErrorAction SilentlyContinue)) {
            $entry = Get-Item -LiteralPath (Join-Path $key.PSPath 'InstallPath') -ErrorAction SilentlyContinue
            if ($entry -and $entry.GetValue('')) { $candidates += (Join-Path ($entry.GetValue('')) 'python.exe') }
        }
    }
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            & $candidate -I -c 'import sys, ctypes, ssl, urllib.request, subprocess, json, platform; assert sys.version_info >= (3,10)' 2>$null
            if ($LASTEXITCODE -eq 0) { return $candidate }
        }
    }
}
$python = Find-UserPython
if (-not $python) {
    $version = '3.13.17'
    $expected = '5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190'
    $download = Join-Path $dir ('python-' + [Guid]::NewGuid().ToString('N') + '.exe')
    try {
        Write-Host 'Installation classique de Python pour le compte Windows actuel...'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$version/python-$version-amd64.exe" -OutFile $download
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $expected) { throw 'Le controle SHA-256 de Python a echoue.' }
        $log = Join-Path $env:LOCALAPPDATA 'SoundLive-NDI-agent-python.log'
        $flags = '/quiet /norestart /log "{0}" InstallAllUsers=0 Include_launcher=0 PrependPath=0 Include_tcltk=1 Include_pip=1 Include_test=0 Include_doc=0' -f $log
        $result = Start-Process -FilePath $download -ArgumentList $flags -Wait -PassThru
        if ($result.ExitCode -notin @(0,3010)) { throw "Installation Python impossible (code $($result.ExitCode)). Journal : $log" }
        $python = Find-UserPython
        if (-not $python) { throw "Python reste inutilisable. Journal : $log" }
    } finally { Remove-Item -LiteralPath $download -Force -ErrorAction SilentlyContinue }
}
Copy-Item (Join-Path $PSScriptRoot 'agent-emetteur.py'),(Join-Path $PSScriptRoot 'diagnostic.py') -Destination $dir -Force
@{server=$server;host=$hostname;token=$token} | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 (Join-Path $dir 'config.json')
$token = $null
& $python -I -c 'import sys; sys.path.insert(0,sys.argv[1]); import diagnostic' $dir
if ($LASTEXITCODE -ne 0) { throw 'Impossible de charger les diagnostics.' }
Write-Host 'Diagnostic Python OK.'
$windowed = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $windowed)) { $windowed = $python }
$action = New-ScheduledTaskAction -Execute $windowed -Argument ('"{0}" --config "{1}"' -f (Join-Path $dir 'agent-emetteur.py'),(Join-Path $dir 'config.json')) -WorkingDirectory $dir
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $dir /grant:r "${account}:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Impossible de donner acces au compte de bureau.' }
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $account
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host 'Agent installe. Verifie son etat dans le monitoring NDI.'
