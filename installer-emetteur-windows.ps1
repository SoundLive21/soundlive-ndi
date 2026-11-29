param([switch]$Desinstaller)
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
Copy-Item (Join-Path $PSScriptRoot 'commun.py'),(Join-Path $PSScriptRoot 'agent-emetteur.py'),(Join-Path $PSScriptRoot 'diagnostic.py'),(Join-Path $PSScriptRoot 'logo_soundlive.py'),(Join-Path $PSScriptRoot 'logo-soundlive.txt') -Destination $dir -Force
& $python (Join-Path $dir 'logo_soundlive.py')
if ($LASTEXITCODE -ne 0) { throw 'Impossible de creer les icones SoundLive.' }
@{server=$server;host=$hostname;token=$token} | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 (Join-Path $dir 'config.json')
$token = $null
& $python -I -c 'import sys; sys.path.insert(0,sys.argv[1]); import diagnostic' $dir
if ($LASTEXITCODE -ne 0) { throw 'Impossible de charger les diagnostics.' }
Write-Host 'Diagnostic Python OK.'
$windowed = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $windowed)) { $windowed = $python }
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $dir /grant:r "${account}:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Impossible de donner acces au compte de bureau.' }
$tray = @'
param([string]$Python,[string]$InstallDir)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$mutex = New-Object Threading.Mutex($false,'Local\SoundLive-NDI-Emetteur-Tray')
if (-not $mutex.WaitOne(0)) { $mutex.Dispose(); return }
$stateDir = Join-Path $env:LOCALAPPDATA 'SoundLive-NDI-Emetteur'
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
$statusFile = Join-Path $stateDir 'status.json'
$logFile = Join-Path $stateDir 'agent.log'
$configFile = Join-Path $InstallDir 'config.json'
$config = Get-Content -LiteralPath $configFile -Raw | ConvertFrom-Json
$script:child = $null
$icons = @{}
$brandFile = New-Object Drawing.Bitmap (Join-Path $InstallDir 'soundlive.png')
try { $brand = New-Object Drawing.Bitmap ($brandFile) } finally { $brandFile.Dispose() }
function Make-Icon([Drawing.Color]$color) {
    $bitmap = New-Object Drawing.Bitmap 32,32
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $brush = New-Object Drawing.SolidBrush $color
    $graphics.DrawImage($brand, (New-Object Drawing.Rectangle 0,0,32,32))
    $graphics.FillEllipse([Drawing.Brushes]::White,19,19,13,13)
    $graphics.FillEllipse($brush,20,20,11,11)
    $handle = $bitmap.GetHicon()
    $icon = [Drawing.Icon]::FromHandle($handle).Clone()
    [void][NativeIcon]::DestroyIcon($handle)
    $brush.Dispose(); $graphics.Dispose(); $bitmap.Dispose()
    return $icon
}
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class NativeIcon { [DllImport("user32.dll")] public static extern bool DestroyIcon(IntPtr h); }'
$icons.online = Make-Icon ([Drawing.Color]::SeaGreen)
$icons.connecting = Make-Icon ([Drawing.Color]::DarkOrange)
$icons.offline = Make-Icon ([Drawing.Color]::Crimson)
$icons.stopped = Make-Icon ([Drawing.Color]::Gray)
$notify = New-Object Windows.Forms.NotifyIcon
$menu = New-Object Windows.Forms.ContextMenuStrip
$info = $menu.Items.Add('Agent SoundLive NDI')
$info.Enabled = $false
$address = $menu.Items.Add(('Regie : ' + $config.server))
$address.Enabled = $false
$last = $menu.Items.Add('Derniere communication : aucune')
$last.Enabled = $false
$version = $menu.Items.Add('Version : 1.1.0')
$version.Enabled = $false
[void]$menu.Items.Add((New-Object Windows.Forms.ToolStripSeparator))
$start = $menu.Items.Add('Demarrer')
$restart = $menu.Items.Add('Redemarrer')
$stop = $menu.Items.Add('Arreter')
$logs = $menu.Items.Add('Consulter les journaux')
$quit = $menu.Items.Add('Quitter')
$notify.ContextMenuStrip = $menu
$notify.Icon = $icons.stopped
$notify.Text = 'SoundLive NDI - Agent arrete'
$notify.Visible = $true
function Stop-Agent {
    if ($script:child) {
        if (-not $script:child.HasExited) { $script:child.Kill(); $script:child.WaitForExit() }
        $script:child.Dispose()
        $script:child = $null
    }
}
function Start-Agent {
    if ($script:child -and -not $script:child.HasExited) { return }
    Stop-Agent
    Remove-Item -LiteralPath $statusFile -Force -ErrorAction SilentlyContinue
    $argsLine = '"{0}" --config "{1}" --status "{2}" --log "{3}"' -f (Join-Path $InstallDir 'agent-emetteur.py'),$configFile,$statusFile,$logFile
    $script:child = Start-Process -FilePath $Python -ArgumentList $argsLine -WorkingDirectory $InstallDir -WindowStyle Hidden -PassThru
}
function Update-Status {
    $state = 'stopped'
    $label = 'Arrete'
    if ($script:child -and -not $script:child.HasExited) {
        $state = 'connecting'; $label = 'Connexion en cours'
        try {
            $data = Get-Content -LiteralPath $statusFile -Raw -ErrorAction Stop | ConvertFrom-Json
            $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [double]$data.updated
            if ($age -gt 20) { $state = 'offline'; $label = 'Diagnostic sans reponse' }
            elseif ($data.state -eq 'online') { $state = 'online'; $label = 'Connecte' }
            elseif ($data.state -eq 'offline') { $state = 'offline'; $label = 'Regie inaccessible' }
            if ($data.last_success) { $last.Text = 'Derniere communication : ' + [DateTimeOffset]::FromUnixTimeSeconds([long]$data.last_success).ToLocalTime().ToString('dd/MM/yyyy HH:mm:ss') }
            if ($data.version) { $version.Text = 'Version : ' + $data.version }
            if ($data.address) { $address.Text = 'Regie : ' + $data.address + ' (' + $(if ($data.transport -eq 'private') { 'HTTPS prive SoundLive' } else { 'HTTPS ACME/public' }) + ')' }
        } catch {}
    } elseif ($script:child) { $state = 'offline'; $label = 'Agent interrompu' }
    $notify.Icon = $icons[$state]
    $notify.Text = 'SoundLive NDI - ' + $label
    $info.Text = 'Agent : ' + $label
    $start.Enabled = -not ($script:child -and -not $script:child.HasExited)
    $stop.Enabled = -not $start.Enabled
}
$start.add_Click({try { Start-Agent; Update-Status } catch { [Windows.Forms.MessageBox]::Show($_.Exception.Message) }})
$restart.add_Click({try { Stop-Agent; Start-Agent; Update-Status } catch { [Windows.Forms.MessageBox]::Show($_.Exception.Message) }})
$stop.add_Click({Stop-Agent; Update-Status})
$script:logWindow = $null
$script:logTimer = $null
function Update-LogWindow {
    if (-not $script:logWindow -or $script:logWindow.IsDisposed) { return }
    $stream = $null
    $reader = $null
    try {
        if (Test-Path -LiteralPath $logFile) {
            $share = [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
            $stream = [IO.File]::Open($logFile, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share)
            $reader = New-Object IO.StreamReader($stream, [Text.Encoding]::UTF8)
            $content = $reader.ReadToEnd()
        } else { $content = '' }
        if ($script:logLevel.SelectedItem -ne 'Tous') {
            $selected = New-Object 'System.Collections.Generic.List[string]'
            $include = $false
            foreach ($line in ($content -split '\r?\n')) {
                if ($line -match '^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)? \[(\w+)\]') {
                    $include = $Matches[1] -eq [string]$script:logLevel.SelectedItem
                }
                if ($include) { $selected.Add($line) }
            }
            $content = $selected -join "`r`n"
        }
        if (-not $content) { $content = 'Aucune entree pour le moment.' }
        $content = $content -replace '\r?\n', "`r`n"
        if ($script:logText.Text -cne $content) {
            $position = $script:logText.SelectionStart
            $length = $script:logText.SelectionLength
            $script:logText.Text = $content
            if ($script:logFollow.Checked) {
                $script:logText.SelectionStart = $script:logText.TextLength
                $script:logText.SelectionLength = 0
                $script:logText.ScrollToCaret()
            } else {
                $script:logText.Select([Math]::Min($position,$script:logText.TextLength), [Math]::Min($length,[Math]::Max(0,$script:logText.TextLength-$position)))
            }
        }
        $script:logStatus.Text = 'Derniere lecture : ' + (Get-Date -Format 'HH:mm:ss')
    } catch {
        $script:logStatus.Text = 'Lecture temporairement indisponible : ' + $_.Exception.Message
    } finally {
        if ($reader) { $reader.Dispose() }
        elseif ($stream) { $stream.Dispose() }
    }
}
function Open-LogWindow {
    if ($script:logWindow -and -not $script:logWindow.IsDisposed) {
        $script:logWindow.WindowState = [Windows.Forms.FormWindowState]::Normal
        $script:logWindow.Activate()
        return
    }
    $script:logWindow = New-Object Windows.Forms.Form
    $script:logWindow.Text = 'SoundLive NDI - Journaux de l agent'
    $script:logWindow.Size = New-Object Drawing.Size(900,500)
    $script:logWindow.MinimumSize = New-Object Drawing.Size(620,300)
    $script:logWindow.StartPosition = 'CenterScreen'
    $script:logWindow.Icon = $icons.online
    $layout = New-Object Windows.Forms.TableLayoutPanel
    $layout.Dock = 'Fill'
    $layout.Padding = New-Object Windows.Forms.Padding(10)
    $layout.ColumnCount = 1
    $layout.RowCount = 3
    [void]$layout.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Percent,100)))
    [void]$layout.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::AutoSize)))
    [void]$layout.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::AutoSize)))
    $script:logText = New-Object Windows.Forms.TextBox
    $script:logText.Multiline = $true
    $script:logText.ReadOnly = $true
    $script:logText.WordWrap = $false
    $script:logText.ScrollBars = 'Both'
    $script:logText.Dock = 'Fill'
    $script:logText.Font = New-Object Drawing.Font('Consolas',10)
    $layout.Controls.Add($script:logText,0,0)
    $actions = New-Object Windows.Forms.FlowLayoutPanel
    $actions.Dock = 'Fill'
    $actions.AutoSize = $true
    $refresh = New-Object Windows.Forms.Button
    $refresh.Text = 'Actualiser'
    $refresh.AutoSize = $true
    $refresh.add_Click({ Update-LogWindow })
    $copy = New-Object Windows.Forms.Button
    $copy.Text = 'Copier'
    $copy.AutoSize = $true
    $copy.add_Click({ if ($script:logText.Text) { [Windows.Forms.Clipboard]::SetText($script:logText.Text) } })
    $script:logLive = New-Object Windows.Forms.CheckBox
    $script:logLive.Text = 'En direct'
    $script:logLive.Checked = $true
    $script:logLive.AutoSize = $true
    $script:logFollow = New-Object Windows.Forms.CheckBox
    $script:logFollow.Text = 'Suivre les nouvelles lignes'
    $script:logFollow.Checked = $true
    $script:logFollow.AutoSize = $true
    $close = New-Object Windows.Forms.Button
    $close.Text = 'Fermer'
    $close.AutoSize = $true
    $close.add_Click({ $script:logWindow.Close() })
    $levelLabel = New-Object Windows.Forms.Label
    $levelLabel.Text = 'Niveau :'
    $levelLabel.AutoSize = $true
    $levelLabel.Margin = New-Object Windows.Forms.Padding(8,7,0,0)
    $script:logLevel = New-Object Windows.Forms.ComboBox
    $script:logLevel.DropDownStyle = 'DropDownList'
    $script:logLevel.Width = 100
    $script:logLevel.Items.AddRange(@('Tous','DEBUG','INFO','WARNING','ERROR','CRITICAL'))
    $script:logLevel.SelectedIndex = 0
    $script:logLevel.add_SelectedIndexChanged({ Update-LogWindow })
    $actions.Controls.AddRange(@($refresh,$copy,$script:logLive,$script:logFollow,$levelLabel,$script:logLevel,$close))
    $layout.Controls.Add($actions,0,1)
    $script:logStatus = New-Object Windows.Forms.Label
    $script:logStatus.AutoSize = $true
    $layout.Controls.Add($script:logStatus,0,2)
    $script:logWindow.Controls.Add($layout)
    $script:logTimer = New-Object Windows.Forms.Timer
    $script:logTimer.Interval = 1000
    $script:logTimer.add_Tick({ if ($script:logLive.Checked) { Update-LogWindow } })
    $script:logWindow.add_FormClosed({
        if ($script:logTimer) { $script:logTimer.Stop(); $script:logTimer.Dispose(); $script:logTimer = $null }
        $script:logWindow = $null
    })
    Update-LogWindow
    $script:logTimer.Start()
    $script:logWindow.Show()
}
$logs.add_Click({try { Open-LogWindow } catch { [Windows.Forms.MessageBox]::Show($_.Exception.Message,'Journaux SoundLive NDI') }})
$quit.add_Click({[Windows.Forms.Application]::ExitThread()})
$notify.add_DoubleClick({[Windows.Forms.MessageBox]::Show(($info.Text + "`r`n" + $address.Text + "`r`n" + $last.Text + "`r`n" + $version.Text),'SoundLive NDI')})
$timer = New-Object Windows.Forms.Timer
$timer.Interval = 1000
$timer.add_Tick({Update-Status})
try { Start-Agent; Update-Status; $timer.Start(); [Windows.Forms.Application]::Run() }
catch { [Windows.Forms.MessageBox]::Show($_.Exception.Message,'SoundLive NDI') }
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }
'@
$trayPath = Join-Path $dir 'agent-tray.ps1'
Set-Content -LiteralPath $trayPath -Value $tray -Encoding UTF8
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
