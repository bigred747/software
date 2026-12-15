@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader — Schwab Status

if not exist "%~dp0launch.py" (
  echo STOP — launch.py missing. Extract Paper-Trader.zip and run FORCE-UPGRADE.bat.
  pause
  exit /b 1
)

set "PY="
for %%I in ("%~dp0runtime\python.exe") do (
  if exist "%%~fI" if %%~zI GTR 10000 set "PY=%%~fI"
)
if not defined PY (
  where py >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  where python >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo Python was not found.
  pause
  exit /b 1
)

echo Using Python: !PY!
!PY! "%~dp0launch.py" schwab-status
echo.
pause
exit /b 0
