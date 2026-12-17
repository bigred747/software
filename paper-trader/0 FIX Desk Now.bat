@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader FIX Desk Now
echo.
echo ============================================================
echo  Paper Trader 2.1.4 — FIX desk now
echo  Updates Documents\Paper Trader only. No OLD folders.
echo ============================================================
echo.

echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 (
  echo STOP — you opened this from inside the zip Temp preview.
  echo That always fails on Windows.
  echo.
  echo Do this instead:
  echo   1. Close this window
  echo   2. Right-click Paper_Trader_2_1_4_Computer.zip
  echo   3. Extract All to Downloads\Paper-Trader-214
  echo   4. Open Downloads\Paper-Trader-214\paper-trader
  echo   5. Double-click 0 FIX Desk Now.bat
  echo.
  pause
  exit /b 1
)

echo Closing old desk locks...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  if not "%%P"=="0" taskkill /F /T /PID %%P >nul 2>&1
)
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '*Paper Trader*' -or $_.CommandLine -like '*Paper Trader*launch.py*' -or $_.MainWindowTitle -like '*Paper Trader*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 3 >nul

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

echo Upgrading Documents\Paper Trader in place...
if /I "!PYCMD!"=="exe" (
  "%PYEXE%" "%~dp0launch.py" force-upgrade > "%TEMP%\paper-trader-fix.txt" 2>&1
) else if /I "!PYCMD!"=="py" (
  py -3 "%~dp0launch.py" force-upgrade > "%TEMP%\paper-trader-fix.txt" 2>&1
) else (
  python "%~dp0launch.py" force-upgrade > "%TEMP%\paper-trader-fix.txt" 2>&1
)
set "ERR=!errorlevel!"
type "%TEMP%\paper-trader-fix.txt"
if not "!ERR!"=="0" (
  echo.
  echo FIX FAILED — a file is still locked.
  echo Task Manager → End task on python.exe, close 127.0.0.1 tabs, run this again.
  pause
  exit /b 1
)

set "DEST=%USERPROFILE%\Documents\Paper Trader"
set "CHECK="
if exist "!DEST!\VERSION" set /p CHECK=<"!DEST!\VERSION"
echo.
echo Documents\Paper Trader VERSION: !CHECK!
if /I not "!CHECK!"=="2.1.4" (
  echo Still not 2.1.4. Close locks and run 0 FIX Desk Now.bat again.
  pause
  exit /b 1
)

findstr /C:"data-dock=\"f401k\">Master 401k" "!DEST!\web\index.html" >nul
if errorlevel 1 (
  echo STOP — web\index.html still has no Master 401k tab.
  echo You upgraded from an OLD zip in Downloads.
  echo Delete every Paper-Trader*.zip in Downloads, download Paper_Trader_2_1_4_Computer.zip,
  echo Extract All, then run this bat from THAT new paper-trader folder.
  pause
  exit /b 1
)
findstr /C:"data-dock=\"optionsdesk\">Options" "!DEST!\web\index.html" >nul
if errorlevel 1 (
  echo STOP — web\index.html still has no Options tab. Use the Computer zip, not an old slim zip.
  pause
  exit /b 1
)
echo Tools tabs verified: Master 401k + Options are in web\index.html

> "%USERPROFILE%\Desktop\Paper Trader.bat" (
  echo @echo off
  echo cd /d "!DEST!"
  echo title Paper Trader !CHECK!
  echo call "Start-Paper-Trader.bat"
)

echo SUCCESS — starting 2.1.4 from Documents only...
echo Close EVERY old Edge tab on 127.0.0.1 first so you are not looking at a cached page.
start "" "!DEST!\Start-Paper-Trader.bat"
exit /b 0

:Missing
echo STOP — incomplete folder. Extract All the computer zip first.
pause
exit /b 1
