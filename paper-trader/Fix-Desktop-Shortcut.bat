@echo off
setlocal EnableExtensions
title Paper Trader — LOUD desktop Start + Stop
color 0A
set "DESK=%USERPROFILE%\Documents\Paper Trader"
if not exist "%DESK%\launch.py" (
  echo Documents\Paper Trader is missing.
  echo Download the FULL Paper-Trader.zip, Extract All, run FORCE-UPGRADE.bat once.
  pause
  exit /b 1
)
echo.
echo  Writing LOUD Desktop controls for:
echo  %DESK%
echo.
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
echo.
echo  LOOK ON YOUR DESKTOP for:
echo    !!! PAPER TRADER               (folder — open it)
echo    !!! START Paper Trader.bat     (green start)
echo    !!! STOP Paper Trader.bat      (red stop)
echo.
echo  Names start with !!! so they float to the TOP of the Desktop.
echo.
pause
exit /b 0
