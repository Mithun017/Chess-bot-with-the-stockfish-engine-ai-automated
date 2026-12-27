$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$exe = (Resolve-Path -LiteralPath (Join-Path $root 'dist\ChessMind AI\ChessMind AI.exe')).Path
$shell = New-Object -ComObject WScript.Shell
$path = Join-Path ([Environment]::GetFolderPath('Desktop')) 'ChessMind AI.lnk'
$link = $shell.CreateShortcut($path)
if ((Test-Path $path) -and $link.TargetPath -ne $exe) { throw 'An unrelated shortcut already exists.' }
$link.TargetPath = $exe
$link.WorkingDirectory = Split-Path $exe -Parent
$link.IconLocation = "$exe,0"
$link.Save()
$shell.CreateShortcut($path).TargetPath
