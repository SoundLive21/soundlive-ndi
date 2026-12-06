param([switch]$Desinstaller,[switch]$MettreAJour)
$ErrorActionPreference = 'Stop'
$name = 'SoundLive-NDI-Emetteur'
$dir = Join-Path $env:ProgramData $name
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Lance PowerShell en administrateur.' }
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'SoundLive-NDI Agent emetteur.lnk'
$desktopShortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'SoundLive-NDI Agent emetteur.lnk'
function Stop-InstalledAgent {
    # Stop only this installation's tray, launcher and Python agent.
    $paths = @('agent-tray.ps1','agent-emetteur.py','lancer-agent.vbs') | ForEach-Object {
        [regex]::Escape((Join-Path $dir $_))
    }
    $pattern = '(?i)(?:^|[\s"])(' + ($paths -join '|') + ')(?=["\s]|$)'
    $processNames = @('powershell.exe','pwsh.exe','python.exe','pythonw.exe','wscript.exe','cscript.exe')
    for ($attempt = 0; $attempt -lt 5; $attempt++) {
        $running = @(Get-CimInstance Win32_Process | Where-Object {
            $_.ProcessId -ne $PID -and $_.Name -in $processNames -and $_.CommandLine -match $pattern
        })
        if (-not $running.Count) { return }
        foreach ($process in ($running | Sort-Object @{Expression={if ($_.Name -in @('powershell.exe','pwsh.exe','wscript.exe','cscript.exe')) {0} else {1}}})) {
            Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Milliseconds 500
    }
    $remaining = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ProcessId -ne $PID -and $_.Name -in $processNames -and $_.CommandLine -match $pattern
    })
    if ($remaining.Count) { throw 'Impossible d arreter les processus de cet agent. Ferme son icone puis reessaie.' }
}
if ($Desinstaller) {
    foreach ($link in @($shortcut,$desktopShortcut)) { Remove-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue }
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    Stop-InstalledAgent
    if (Test-Path -LiteralPath $dir) {
        if ((Get-Location).Provider.Name -eq 'FileSystem' -and ((Get-Location).Path -eq $dir -or (Get-Location).Path.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase))) {
            Set-Location $env:TEMP
        }
        Remove-Item -LiteralPath $dir -Recurse -Force
    }
    return
}
if ($MettreAJour) {
    if (-not (Test-Path -LiteralPath (Join-Path $dir 'config.json') -PathType Leaf)) { throw 'Agent non installe.' }
} else {
do {
    $server = (Read-Host 'Adresse de la regie (ex. https://192.168.56.1:8766 ou http://192.168.56.1:8765)').Trim()
    $uri = $null
    $validServer = [Uri]::TryCreate($server,[UriKind]::Absolute,[ref]$uri) -and $uri.Scheme -in @('http','https') -and $uri.Host -and -not $uri.UserInfo -and $uri.AbsolutePath -eq '/' -and -not $uri.Query -and -not $uri.Fragment
    if (-not $validServer) { Write-Host 'Adresse de regie invalide. Saisis une adresse complete avec le port de la regie.' -ForegroundColor Yellow }
} until ($validServer)
$server = $server.TrimEnd('/')
do {
    $hostname = (Read-Host "Nom du PC emetteur annonce par NDI [$env:COMPUTERNAME]").Trim()
    if (-not $hostname) { $hostname = $env:COMPUTERNAME }
} until ($hostname.Length -le 128 -and $hostname.Length -gt 0)
$secure = Read-Host 'Jeton individuel de la regie' -AsSecureString
$token = [Net.NetworkCredential]::new('', $secure).Password
if ($token -cnotmatch '^[0-9a-f]{64}$') { throw 'Jeton invalide.' }
}
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
Stop-InstalledAgent
New-Item -ItemType Directory -Path $dir -Force | Out-Null
& icacls.exe $dir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Impossible de proteger le dossier.' }
# Use the ordinary CPython installation under the desktop account, never
# execute user-writable Python as SYSTEM. The agent starts manually.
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
Copy-Item (Join-Path $PSScriptRoot 'commun.py'),(Join-Path $PSScriptRoot 'agent-emetteur.py'),(Join-Path $PSScriptRoot 'diagnostic.py'),(Join-Path $PSScriptRoot 'agent_update.py'),(Join-Path $PSScriptRoot 'versions_regie.py'),(Join-Path $PSScriptRoot 'mise_a_jour.py'),(Join-Path $PSScriptRoot 'agent-update-windows.ps1'),(Join-Path $PSScriptRoot 'agent-tray.ps1'),(Join-Path $PSScriptRoot 'logo_soundlive.py'),(Join-Path $PSScriptRoot 'logo-soundlive.txt') -Destination $dir -Force
& $python (Join-Path $dir 'logo_soundlive.py')
if ($LASTEXITCODE -ne 0) { throw 'Impossible de creer les icones SoundLive.' }
if (-not $MettreAJour) { @{server=$server;host=$hostname;token=$token} | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 (Join-Path $dir 'config.json') }
$token = $null
& $python -I -c 'import sys; sys.path.insert(0,sys.argv[1]); import diagnostic' $dir
if ($LASTEXITCODE -ne 0) { throw 'Impossible de charger les diagnostics.' }
Write-Host 'Diagnostic Python OK.'
$windowed = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $windowed)) { $windowed = $python }
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $dir /grant:r "${account}:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Impossible de donner acces au compte de bureau.' }
$trayPath = Join-Path $dir 'agent-tray.ps1'

$powershellPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$command = '"{0}" -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "{1}" -Python "{2}" -InstallDir "{3}"' -f $powershellPath,$trayPath,$windowed,$dir
$vbsPath = Join-Path $dir 'lancer-agent.vbs'
$vbs = 'CreateObject("WScript.Shell").Run "' + $command.Replace('"','""') + '", 0, False'
Set-Content -LiteralPath $vbsPath -Value $vbs -Encoding Unicode
$shell = New-Object -ComObject WScript.Shell
foreach ($link in @($shortcut,$desktopShortcut)) {
    $lnk = $shell.CreateShortcut($link)
    $lnk.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'
    $lnk.Arguments = '"{0}"' -f $vbsPath
    $lnk.IconLocation = (Join-Path $dir 'soundlive.ico') + ',0'
    $lnk.WorkingDirectory = $dir
    $lnk.Description = 'Demarrer manuellement l agent emetteur SoundLive NDI'
    $lnk.Save()
}
Write-Host 'Agent installe, sans demarrage automatique. Lance le raccourci SoundLive-NDI Agent emetteur depuis le bureau ou le menu Demarrer.'
