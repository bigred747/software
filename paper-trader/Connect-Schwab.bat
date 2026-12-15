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

set "PY="
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if not defined PY if exist "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" set "PY=%USERPROFILE%\Documents\Paper Trader\runtime\python.exe"
if not defined PY (
  echo Bundled runtime\python.exe not found.
  echo Open Start-Paper-Trader.bat from the FULL Extract All folder first.
  echo Or download:
  echo   https://github.com/bigred747/software/raw/paper-trader-2.0.6/Paper-Trader.zip
  pause
  exit /b 1
)

echo --- Key status ---
"%PY%" "%~dp0launch.py" schwab-status
echo.
echo --- Connect ---
"%PY%" "%~dp0launch.py" schwab-connect %*
echo.
echo If status said missing keys, run:  notepad .env
echo   SCHWAB_APP_KEY=your-client-id
echo   SCHWAB_APP_SECRET=your-client-secret
echo   SCHWAB_CALLBACK_URL=https://127.0.0.1
echo Save, then run Connect-Schwab.bat again.
echo If no browser opened, copy the authorize URL into Edge yourself.
pause
exit /b 0
