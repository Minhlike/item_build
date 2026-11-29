$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    uv run python packaging/generate_icon.py
    uv run pyinstaller --noconfirm --clean packaging/thane_intelligence_engine.spec
    $ExePath = Join-Path $Root "dist\Thane Intelligence Engine.exe"
    if (-not (Test-Path $ExePath)) {
        throw "Build succeeded but EXE not found at $ExePath"
    }
    $Info = Get-Item $ExePath
    Write-Host ("Built: {0} ({1:N2} MB)" -f $Info.FullName, ($Info.Length / 1MB))
}
finally {
    Pop-Location
}
