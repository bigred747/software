@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader — Connect Schwab
echo ============================================================
echo  Schwab Connect from CMD
echo  Desk folder: %CD%
echo  Keys file:   %CD%\.env
echo  Keys stay in that file on disk. CMD does not store them.
echo ============================================================
echo.

if not exist "%~dp0launch.py" (
  echo STOP — launch.py is missing from this folder.
  echo Right-click Paper-Trader.zip - Extract All - run FORCE-UPGRADE.bat from the extract.
  pause
  exit /b 1
)

rem Prefer a real bundled runtime (skip 0-byte / broken stubs), else system Python.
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
  echo Python was not found. Install Python 3 or re-extract Paper-Trader.zip.
  pause
  exit /b 1
)

echo Using Python: !PY!
echo.
echo --- Key status ---
!PY! "%~dp0launch.py" schwab-status
echo.
echo --- Connect ---
!PY! "%~dp0launch.py" schwab-connect %*
echo.
echo If status said missing keys, run:  notepad .env
echo   SCHWAB_APP_KEY=your-client-id
echo   SCHWAB_APP_SECRET=your-client-secret
echo   SCHWAB_CALLBACK_URL=https://127.0.0.1
echo Save, then run Connect-Schwab.bat again.
echo If no browser opened, copy the authorize URL into Edge yourself.
pause
exit /b 0
