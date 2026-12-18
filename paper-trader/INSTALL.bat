@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader INSTALL
echo.
echo ============================================================
echo  INSTALL Paper Trader 2.1.23 into Documents\Paper Trader
echo ============================================================
echo.

echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 (
  echo You opened this from the zip Temp preview.
  echo That is OK — this installer will find the zip in Downloads and finish.
  echo.
)

echo Closing old desk locks...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  if not "%%P"=="0" taskkill /F /T /PID %%P >nul 2>&1
)
taskkill /F /IM python.exe >nul 2>&1
taskkill /F /IM pythonw.exe >nul 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '*Paper Trader*' -or $_.CommandLine -like '*Paper Trader*' -or $_.CommandLine -like '*paper_trader*' -or $_.CommandLine -like '*8765*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 4 >nul

rem If this folder is a full extracted pack, upgrade from here.
if exist "%~dp0launch.py" if exist "%~dp0VERSION" if exist "%~dp0web\app.js" (
  set /p HERESEAL=<"%~dp0VERSION"
  echo This folder seal: !HERESEAL!
  if /I "!HERESEAL!"=="2.1.23" goto UpgradeHere
)

echo Looking for Paper-Trader-2.1.23.zip in Downloads / Desktop...
call "%~dp0Start-Paper-Trader.bat"
exit /b %ERRORLEVEL%

:UpgradeHere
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
  echo STOP - no Python. Use the FULL computer zip ^(not slim^).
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
  echo Still locked. Task Manager - End task python.exe
  echo Close every 127.0.0.1 Edge tab, wait 10 seconds, run this again.
  pause
  exit /b 1
)

set "DEST=%USERPROFILE%\Documents\Paper Trader"
set "CHECK="
if exist "!DEST!\VERSION" set /p CHECK=<"!DEST!\VERSION"
echo.
echo Documents\Paper Trader VERSION: !CHECK!
if /I not "!CHECK!"=="2.1.23" (
  echo STOP - Documents still shows !CHECK! ^(need 2.1.23^).
  echo The upgrade did not land. Close Edge completely, End python.exe, run INSTALL.bat again.
  pause
  exit /b 1
)
findstr /C:"install.bat" "!DEST!\paper_trader\guard.py" >nul
if errorlevel 1 (
  echo STOP - Documents VERSION is 2.1.15 but Safe allowlist is missing.
  echo Wrong/partial copy. Delete Documents\Paper Trader, run INSTALL.bat again from the 2.1.15 extract.
  pause
  exit /b 1
)
findstr /C:"Match All signals: Artex" "!DEST!\web\app.js" >nul
if errorlevel 1 (
  echo STOP - Documents web\app.js is still the old Safe/process paint.
  echo Close Edge, End python.exe, run INSTALL.bat again.
  pause
  exit /b 1
)
> "%USERPROFILE%\Desktop\Paper-Trader-SEAL.txt" echo Paper Trader seal !CHECK! installed into Documents\Paper Trader
echo.
echo SUCCESS — seal !CHECK! in Documents. Close EVERY Edge tab on 127.0.0.1, then starting...
timeout /t 2 >nul
start "" "!DEST!\Start-Paper-Trader.bat"
exit /b 0
