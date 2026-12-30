$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
$exe = Join-Path $root 'dist\ChessMind AI\ChessMind AI.exe'
$icon = Join-Path $root 'icon.ico'

if (!(Test-Path $icon)) {
    & (Join-Path $root '.venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'resources.py')
}

$target = if (Test-Path $pythonw) { $pythonw } else { $exe }
$args = if ($target -eq $pythonw) { 'main.py --attach' } else { '' }
$workDir = if ($target -eq $pythonw) { $root } else { Split-Path $exe -Parent }
$iconLoc = if (Test-Path $icon) { "$icon,0" } else { "$target,0" }

$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$destinations = @(
    (Join-Path $root 'ChessMind AI.lnk'),
    (Join-Path $desktop 'ChessMind AI.lnk')
)

foreach ($path in $destinations) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $target
    $link.Arguments = $args
    $link.WorkingDirectory = $workDir
    $link.IconLocation = $iconLoc
    $link.Description = 'ChessMind AI - Stockfish 19 + 2D OCR Assistant'
    $link.Save()
    Write-Output "Shortcut saved: $path"
}
