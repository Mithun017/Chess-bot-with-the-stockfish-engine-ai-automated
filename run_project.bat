@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "mode=desktop"
if "%~1"=="" goto prepare
for %%M in (desktop web classroom online attach local check) do if /i "%~1"=="%%M" set "mode=%%M"
if /i "%~1"=="%mode%" goto prepare
echo Usage: run_project.bat [desktop^|web^|classroom^|online^|attach^|local^|check]
popd
exit /b 2

:prepare
set "python=.venv\Scripts\python.exe"
set "pythonw=.venv\Scripts\pythonw.exe"
if not exist "main.py" goto failed
if not exist "%python%" goto setup
if not exist "%pythonw%" goto setup
if not exist "engines\stockfish\stockfish*.exe" goto setup
goto ready

:setup
if "%mode%"=="check" goto failed
echo Preparing the project environment and Stockfish...
powershell.exe -NoProfile -File ".\scripts\setup.ps1"
if errorlevel 1 goto failed

:ready
"%python%" main.py --check
if errorlevel 1 goto failed
if "%mode%"=="check" goto done
start "Chess.com Stockfish bridge" "%pythonw%" "main.py" "--%mode%"
if errorlevel 1 goto failed
:done
popd
exit /b 0

:failed
echo Could not start ChessMind. Check scripts\setup.ps1 and data\application.log.
if not "%mode%"=="check" pause
popd
exit /b 1
