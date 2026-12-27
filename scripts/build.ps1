$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = '.\.venv\Scripts\python.exe'
if (!(Test-Path $py)) { & .\scripts\setup.ps1 }
& $py scripts/resources.py
if ($LASTEXITCODE) { throw 'Resource preparation failed' }
$target = 'dist/ChessMind AI'
if (Test-Path $target) {
    $backup = Join-Path (Resolve-Path 'build') ('Previous build ' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    $source = (Resolve-Path -LiteralPath $target).Path
    if ($source -ne (Join-Path $PWD 'dist\ChessMind AI') -or
        (Split-Path $backup -Parent) -ne (Join-Path $PWD 'build')) { throw 'Unexpected build path.' }
    Move-Item -LiteralPath $source -Destination $backup
}
& $py -m PyInstaller --noupx --onedir --windowed --name 'ChessMind AI' --icon assets/chessmind.ico --collect-data uiautomation --hidden-import win32timezone --exclude-module pytest --exclude-module tkinter main.py
if ($LASTEXITCODE) { throw 'Build failed' }
Copy-Item config.json,THIRD_PARTY.md,requirements.lock.txt,licenses -Recurse -Destination $target
New-Item -ItemType Directory -Force "$target/engines" | Out-Null
Copy-Item engines/stockfish -Recurse -Destination "$target/engines"
if ($backup -and (Test-Path "$backup/data")) {
    Copy-Item -LiteralPath "$backup/data" -Recurse -Destination $target
    Copy-Item -LiteralPath "$backup/config.json" -Destination $target
}
Write-Host "Ready: $target/ChessMind AI.exe"
