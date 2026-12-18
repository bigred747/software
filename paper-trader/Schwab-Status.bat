@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader - Schwab Status

if not exist "%~dp0launch.py" (
  echo STOP - launch.py missing. Extract Paper-Trader.zip and run FORCE-UPGRADE.bat.
  pause
  exit /b 1
)

call :PickPython
if errorlevel 1 (
  echo Python was not found.
  pause
  exit /b 1
)

echo Using Python: !PYLABEL!
call :RunPy "%~dp0launch.py" schwab-status
echo.
pause
exit /b 0

:PickPython
set "PYEXE="
set "PYCMD="
set "PYLABEL="
for %%I in ("%~dp0runtime\python.exe") do (
  if exist "%%~fI" if %%~zI GTR 10000 (
    set "PYEXE=%%~fI"
    set "PYCMD=exe"
    set "PYLABEL=%%~fI"
  )
)
if not defined PYEXE (
  where py >nul 2>&1
  if not errorlevel 1 (
    set "PYCMD=py"
    set "PYLABEL=py -3"
  )
)
if not defined PYEXE if not defined PYCMD (
  where python >nul 2>&1
  if not errorlevel 1 (
    set "PYCMD=python"
    set "PYLABEL=python"
  )
)
if not defined PYCMD exit /b 1
exit /b 0

:RunPy
if /I "!PYCMD!"=="exe" (
  "%PYEXE%" %*
  exit /b !ERRORLEVEL!
)
if /I "!PYCMD!"=="py" (
  py -3 %*
  exit /b !ERRORLEVEL!
)
python %*
exit /b !ERRORLEVEL!
