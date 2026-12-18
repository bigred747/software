@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader UNLOCK then FIX
echo.
echo ============================================================
echo  UNLOCK locks, then upgrade Documents\Paper Trader
echo  Do NOT run this from inside the zip Temp preview.
echo ============================================================
echo.

echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 (
  echo STOP — you opened this from the zip Temp folder.
  echo.
  echo Do this instead:
  echo   1. Close this window
  echo   2. Close EVERY Edge tab on 127.0.0.1
  echo   3. Right-click Paper-Trader-2.1.11.zip in Downloads
  echo   4. Extract All to Downloads\Paper-Trader-2111
  echo   5. Open that folder
  echo   6. Double-click UNLOCK-THEN-FIX.bat
  echo.
  pause
  exit /b 1
)

echo Closing desk locks (port 8765, python, Paper Trader)...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  if not "%%P"=="0" taskkill /F /T /PID %%P >nul 2>&1
)
taskkill /F /IM python.exe >nul 2>&1
taskkill /F /IM pythonw.exe >nul 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '*Paper Trader*' -or $_.ExecutablePath -like '*\runtime\python.exe' -or $_.CommandLine -like '*Paper Trader*' -or $_.CommandLine -like '*paper_trader*' -or $_.CommandLine -like '*8765*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
echo Waiting 5 seconds for Windows to release mapped files...
timeout /t 5 >nul

if not exist "%~dp0launch.py" goto Missing
if not exist "%~dp0VERSION" goto Missing
if not exist "%~dp0web\app.js" goto Missing

set "PYEXE="
set "PYCMD="
for %%I in ("%~dp0runtime\python.exe") do (
  if exist "%%~fI" if %%~zI GTR 10000 (
    set "PYEXE=%%~fI"
    set "PYCMD=exe"
  )
)
if not defined PYEXE (
  where py >nul 2>&1
  if not errorlevel 1 set "PYCMD=py"
)
if not defined PYEXE if not defined PYCMD (
  where python >nul 2>&1
  if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
  echo STOP - no Python. Use the FULL computer zip with runtime\.
  pause
  exit /b 1
)

echo Upgrading Documents\Paper Trader...
if /I "!PYCMD!"=="exe" (
  "%PYEXE%" "%~dp0launch.py" force-upgrade
) else if /I "!PYCMD!"=="py" (
  py -3 "%~dp0launch.py" force-upgrade
) else (
  python "%~dp0launch.py" force-upgrade
)
if errorlevel 1 (
  echo.
  echo Still locked. Open Task Manager:
  echo   End task on python.exe and any Paper Trader window
  echo Close Edge tabs on 127.0.0.1, wait 10 seconds, run this again.
  pause
  exit /b 1
)

set "DEST=%USERPROFILE%\Documents\Paper Trader"
set "CHECK="
if exist "!DEST!\VERSION" set /p CHECK=<"!DEST!\VERSION"
echo.
echo Documents\Paper Trader VERSION: !CHECK!
echo SUCCESS — starting from Documents only...
start "" "!DEST!\Start-Paper-Trader.bat"
exit /b 0

:Missing
echo STOP — incomplete folder. Extract All the computer zip first.
pause
exit /b 1
