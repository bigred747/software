@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader 2.0.10 — beside (does not touch Documents)
echo.
echo ============================================================
echo  Open THIS 2.0.10 pack beside your working desk
echo  - Does NOT replace Documents\Paper Trader
echo  - Does NOT change Desktop\Paper Trader.bat
echo  - Uses port 8766 ^(your usual desk stays on 8765^)
echo ============================================================
echo.
echo Keep your good 2.0.6 window open. This opens a second Edge tab.
echo.

echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 (
  echo STOP — opened from inside the zip Temp folder.
  echo Right-click Paper-Trader.zip - Extract All - then run Open-Beside.bat there.
  pause
  exit /b 1
)

if not exist "%~dp0launch.py" (
  echo Missing launch.py. Extract All the FULL zip first.
  pause
  exit /b 1
)
if not exist "%~dp0VERSION" (
  echo Missing VERSION. Extract All the FULL zip first.
  pause
  exit /b 1
)

set "SEAL="
set /p SEAL=<"%~dp0VERSION"
echo This folder seal: !SEAL!
echo Folder: %~dp0
echo.

set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" (
  echo Missing runtime\python.exe — use the FULL zip, not slim.
  pause
  exit /b 1
)

echo --- Schwab key check ---
"%PY%" "%~dp0launch.py" schwab-status
echo.
echo Leave this black window open. Edge opens http://127.0.0.1:8766/
echo Top Connect + Desk extras Connect both open the Schwab window + finish box.
"%PY%" "%~dp0launch.py" serve --here --port 8766
if errorlevel 1 (
  echo.
  echo Could not start beside mode. Is port 8766 already in use?
  echo Close any other 2.0.10 window, then try again.
)
pause
exit /b 0
