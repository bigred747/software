@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Stop Paper Trader Fibs Lab
echo Stopping Fibs Lab desk + Bot score on this computer...
echo Paper only - Live stays locked. Main Paper Trader desk is untouched.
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
echo Python was not found. Close the Fibs Lab black window and Edge tab.
timeout /t 4 >nul
exit /b 1

:Done
echo.
echo Done. Fibs Lab stopped.
echo Start again with Desktop !!! START Paper Trader Fibs Lab.bat
timeout /t 2 >nul
exit /b 0
