$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    # Stop running app processes cleanly before overwriting EXE in place
    Get-Process -Name "Thane Intelligence Engine" -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 300

    uv run python packaging/generate_icon.py
    uv run pyinstaller --noconfirm --clean packaging/thane_intelligence_engine.spec

    $ExePath = Join-Path $Root "dist\Thane Intelligence Engine.exe"
    if (-not (Test-Path $ExePath)) {
        throw "Build succeeded but EXE not found at $ExePath"
    }

    # Clean up temporary PyInstaller build artifacts
    $BuildDir = Join-Path $Root "build"
    if (Test-Path $BuildDir) {
        Remove-Item $BuildDir -Recurse -Force
    }

    $Info = Get-Item $ExePath
    Write-Host ("Built: {0} ({1:N2} MB)" -f $Info.FullName, ($Info.Length / 1MB))
}
finally {
    Pop-Location
}
