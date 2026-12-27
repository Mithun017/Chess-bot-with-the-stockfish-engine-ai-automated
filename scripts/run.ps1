$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if (!(Test-Path .venv/Scripts/python.exe)) { & .\scripts\setup.ps1 }
& .\.venv\Scripts\python.exe main.py
