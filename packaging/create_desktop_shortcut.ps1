$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$ExePath = Join-Path $Root "dist\Thane Intelligence Engine.exe"
if (-not (Test-Path $ExePath)) {
    throw "Executable not found: $ExePath. Run packaging/build_windows.ps1 first."
}

$DesktopDir = [Environment]::GetFolderPath("Desktop")
if (-not (Test-Path $DesktopDir)) {
    throw "Desktop directory not found: $DesktopDir"
}

$ShortcutPath = Join-Path $DesktopDir "Thane Intelligence Engine.lnk"
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $ExePath
$Shortcut.WorkingDirectory = (Split-Path -Parent $ExePath)
$Shortcut.IconLocation = "$ExePath,0"
$Shortcut.Description = "Thane Intelligence Engine v1.0 Beta (Offline)"
$Shortcut.Save()

Write-Host "Shortcut created: $ShortcutPath -> $ExePath"
