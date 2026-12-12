@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Stop Paper Trader
echo Stopping Paper Trader desk + Bot score on this computer...
echo Paper only — Live stays locked. No broker orders.
set "PY="
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if not defined PY (
  where python >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  where py >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  echo Python was not found. Close the black Paper Trader window and the Edge desk tab.
  timeout /t 4 >nul
  exit /b 1
)
"%PY%" "%~dp0launch.py" stop
echo.
echo Done. Desk stopped.
echo Start again with Desktop\Paper Trader.bat
timeout /t 2 >nul
exit /b 0
