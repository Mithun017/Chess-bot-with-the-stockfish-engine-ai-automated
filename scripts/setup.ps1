$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$python = '.\.venv\Scripts\python.exe'
if (!(Test-Path $python)) {
    py -3 -c "import sys; assert sys.version_info >= (3,11)"
    if ($LASTEXITCODE) { throw 'Install Python 3.12 x64 first.' }
    py -3 -m venv .venv
}
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
$binary = 'engines/stockfish/stockfish-windows-x86-64-universal.exe'
if (!(Test-Path $binary)) {
    New-Item -ItemType Directory -Force engines | Out-Null
    $url = 'https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip'
    $hash = '3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7'
    $zip = 'engines/stockfish.zip'
    if (!(Test-Path $zip)) { Invoke-WebRequest $url -OutFile $zip }
    if ((Get-FileHash $zip).Hash -ne $hash) { throw 'Stockfish archive did not pass verification' }
    Expand-Archive $zip -DestinationPath engines
}
$reply = 'uci','isready','quit' | & (Resolve-Path $binary)
if ($reply -notcontains 'uciok' -or $reply -notcontains 'readyok') { throw 'UCI failed' }
Write-Host 'ChessMind is ready. Use scripts/run.ps1.'
