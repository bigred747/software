@echo off
setlocal EnableExtensions
title Paper Trader — fix desktop Start + Stop shortcuts
set "DESK=%USERPROFILE%\Documents\Paper Trader"
if not exist "%DESK%\launch.py" (
  echo Documents\Paper Trader is missing.
  echo Download the FULL Paper-Trader.zip, Extract All, run FORCE-UPGRADE.bat once.
  pause
  exit /b 1
)
echo Writing Desktop Start + Stop shortcuts for:
echo %DESK%
set "PY="
if exist "%DESK%\runtime\python.exe" set "PY=%DESK%\runtime\python.exe"
if not defined PY (
  where python >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  where py >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  echo Python was not found. Open Documents\Paper Trader after FORCE-UPGRADE.
  pause
  exit /b 1
)
"%PY%" "%DESK%\launch.py" desktop-link
echo Removing leftover PaperTrader-setup folders...
for /d %%D in ("%USERPROFILE%\Documents\PaperTrader-setup*") do rmdir /s /q "%%D" 2>nul
echo.
echo Desktop shortcuts:
echo   Paper Trader.bat        = START
echo   Stop Paper Trader.bat   = STOP
echo Then for Schwab keys: Connect-Schwab.bat in Documents\Paper Trader
pause
exit /b 0
