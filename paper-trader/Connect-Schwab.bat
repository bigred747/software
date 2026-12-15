@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader - Connect Schwab
echo ============================================================
echo  Schwab Connect from CMD
echo  Desk folder: %CD%
echo  Keys file:   %CD%\.env
echo  Keys stay in that file on disk. CMD does not store them.
echo ============================================================
echo.

if not exist "%~dp0launch.py" (
  echo STOP - launch.py is missing from this folder.
  echo Right-click Paper-Trader.zip - Extract All - run FORCE-UPGRADE.bat from the extract.
  pause
  exit /b 1
)

call :PickPython
if errorlevel 1 (
  echo Python was not found. Install Python 3 or re-extract Paper-Trader.zip.
  pause
  exit /b 1
)

echo Using Python: !PYLABEL!
echo.
echo --- Key status ---
call :RunPy "%~dp0launch.py" schwab-status
echo.
echo --- Connect ---
call :RunPy "%~dp0launch.py" schwab-connect %*
echo.
echo If status said missing keys, run:  notepad .env
echo   SCHWAB_APP_KEY=your-client-id
echo   SCHWAB_APP_SECRET=your-client-secret
echo   SCHWAB_CALLBACK_URL=https://127.0.0.1
echo Save, then run Connect-Schwab.bat again.
echo If no browser opened, copy the authorize URL into Edge yourself.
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
