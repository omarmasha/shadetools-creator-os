$ErrorActionPreference = "Stop"
$Base = Split-Path -Parent $MyInvocation.MyCommand.Path
$Pythonw = Join-Path $Base ".venv\Scripts\pythonw.exe"
$App = Join-Path $Base "desktop_app.py"
$Icon = Join-Path $Base "assets\shadetools_s.ico"
$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $Desktop "ShadeTools Creator OS.lnk"

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $Pythonw
$Shortcut.Arguments = '"' + $App + '"'
$Shortcut.WorkingDirectory = $Base
$Shortcut.IconLocation = $Icon
$Shortcut.Description = "ShadeTools Creator OS"
$Shortcut.Save()
Write-Host "Desktop shortcut created: $ShortcutPath"
