$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Create venv first: py -3.11 -m venv venv'
}
Push-Location $PSScriptRoot
try {
    & $python -m pip install -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw 'Installing build dependencies failed.' }
    foreach ($spec in @('HardsubStudio.spec', 'HardsubStudioUpdater.spec')) {
        & $python -m PyInstaller --noconfirm --distpath . --workpath build $spec
        if ($LASTEXITCODE -ne 0) { throw "Build failed: $spec" }
    }
} finally {
    Pop-Location
}
