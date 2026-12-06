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
$version = $menu.Items.Add('Version : 1.1.3')
$version.Enabled = $false
[void]$menu.Items.Add((New-Object Windows.Forms.ToolStripSeparator))
$start = $menu.Items.Add('Demarrer')
$restart = $menu.Items.Add('Redemarrer')
$stop = $menu.Items.Add('Arreter')
$upgrade = $menu.Items.Add('Mettre a jour l agent')
$upgrade.Enabled = $false
$script:updateJob = $null
$script:notifiedUpdate = ''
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
    $upgrade.Enabled = $false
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
            if ($age -le 20 -and $data.update.state -eq 'awaiting_approval' -and $data.update.id -cmatch '^[a-f0-9]{32}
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
$upgrade.add_Click({
    $job = $script:updateJob
    if (-not $job -or $job.id -cnotmatch '^[a-f0-9]{32}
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
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }) {
                $script:updateJob = $data.update
                $upgrade.Text = 'Installer la version ' + $data.update.target
                $upgrade.Enabled = $true
                if ($script:notifiedUpdate -ne $data.update.id) {
                    $script:notifiedUpdate = $data.update.id
                    $notify.ShowBalloonTip(5000,'SoundLive NDI','Mise a jour demandee par la regie. Ouvre le menu de l agent pour la valider.',[Windows.Forms.ToolTipIcon]::Info)
                }
            }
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
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() } -or $job.target -cnotmatch '^\d+\.\d+\.\d+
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
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }) {
                $script:updateJob = $data.update
                $upgrade.Text = 'Installer la version ' + $data.update.target
                $upgrade.Enabled = $true
                if ($script:notifiedUpdate -ne $data.update.id) {
                    $script:notifiedUpdate = $data.update.id
                    $notify.ShowBalloonTip(5000,'SoundLive NDI','Mise a jour demandee par la regie. Ouvre le menu de l agent pour la valider.',[Windows.Forms.ToolTipIcon]::Info)
                }
            }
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
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() } -or $job.release -cnotmatch '^\d+\.\d+\.\d+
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
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }) {
                $script:updateJob = $data.update
                $upgrade.Text = 'Installer la version ' + $data.update.target
                $upgrade.Enabled = $true
                if ($script:notifiedUpdate -ne $data.update.id) {
                    $script:notifiedUpdate = $data.update.id
                    $notify.ShowBalloonTip(5000,'SoundLive NDI','Mise a jour demandee par la regie. Ouvre le menu de l agent pour la valider.',[Windows.Forms.ToolTipIcon]::Info)
                }
            }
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
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }) { return }
    try {
        $script:updateJob = $null
        $upgrade.Enabled = $false
        $helper = Join-Path $InstallDir 'agent-update-windows.ps1'
        $archive = Join-Path $stateDir ('agent-'+$job.id+'.zip')
        $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $argsLine = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Archive "{1}" -Release {2} -Target {3}' -f $helper,$archive,$job.release,$job.target
        $p = Start-Process -FilePath $ps -ArgumentList $argsLine -Verb RunAs -Wait -PassThru
        if ($p.ExitCode -ne 0) { throw 'La verification ou l installation de la publication a echoue.' }
        Stop-Agent
        Start-Agent
        Remove-Item -LiteralPath $archive,($archive+'.sig') -Force -ErrorAction SilentlyContinue
        [void][Windows.Forms.MessageBox]::Show('Agent mis a jour et redemarre.','SoundLive NDI')
    } catch { [void][Windows.Forms.MessageBox]::Show($_.Exception.Message,'Mise a jour SoundLive NDI') }
    finally { Update-Status }
})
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
finally { $timer.Stop(); if ($script:logWindow -and -not $script:logWindow.IsDisposed) { $script:logWindow.Close() }; Stop-Agent; $notify.Visible = $false; $notify.Dispose(); $menu.Dispose(); $timer.Dispose(); foreach ($icon in $icons.Values) { $icon.Dispose() }; $brand.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }) {
                $script:updateJob = $data.update
                $upgrade.Text = 'Installer la version ' + $data.update.target
                $upgrade.Enabled = $true
                if ($script:notifiedUpdate -ne $data.update.id) {
                    $script:notifiedUpdate = $data.update.id
                    $notify.ShowBalloonTip(5000,'SoundLive NDI','Mise a jour demandee par la regie. Ouvre le menu de l agent pour la valider.',[Windows.Forms.ToolTipIcon]::Info)
                }
            }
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
