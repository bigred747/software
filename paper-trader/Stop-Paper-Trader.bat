@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Stop Paper Trader
echo Stopping Paper Trader desk + Bot score on this computer...
echo Paper only - Live stays locked. No broker orders.
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch.py" stop
  goto Done
)
where python >nul 2>&1
if not errorlevel 1 (
  python "%~dp0launch.py" stop
  goto Done
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 "%~dp0launch.py" stop
  goto Done
)
echo Python was not found. Close the black Paper Trader window and the Edge desk tab.
timeout /t 4 >nul
exit /b 1

:Done
echo.
echo Done. Desk stopped.
echo Start again with Desktop !!! START Paper Trader.bat
timeout /t 2 >nul
exit /b 0
