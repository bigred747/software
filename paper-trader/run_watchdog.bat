@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Paper Trader - Watchdog
set "PYEXE="
set "ARGS=%*"
set "QUIET="
if /I "%~1"=="--silent" (
  set "QUIET=1"
  set "ARGS="
)
if exist "%~dp0.venv\Scripts\activate.bat" (
  call "%~dp0.venv\Scripts\activate.bat"
  set "PYEXE=%~dp0.venv\Scripts\python.exe"
  goto Run
)
if exist "%~dp0venv\Scripts\activate.bat" (
  call "%~dp0venv\Scripts\activate.bat"
  set "PYEXE=%~dp0venv\Scripts\python.exe"
  goto Run
)
if exist "%~dp0runtime\python.exe" (
  set "PYEXE=%~dp0runtime\python.exe"
  goto Run
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 "%~dp0watchdog_service.py" %ARGS%
  goto Done
)
where python >nul 2>&1
if not errorlevel 1 (
  python "%~dp0watchdog_service.py" %ARGS%
  goto Done
)
echo Python was not found. Extract the full Paper-Trader.zip first.
cmd /c exit 1
goto Done

:Run
"%PYEXE%" "%~dp0watchdog_service.py" %ARGS%

:Done
set "ERR=%ERRORLEVEL%"
if not defined QUIET if not "%ERR%"=="0" pause
exit /b %ERR%
