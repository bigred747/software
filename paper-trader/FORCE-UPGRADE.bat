@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader FORCE UPGRADE
echo.
echo ============================================================
echo  FORCE UPGRADE - moves old Documents\Paper Trader aside
echo  then MOVES this extract into Documents ^(one install^)
echo  Not a second zip Extract All.
echo ============================================================
echo.

echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 goto FromTempZip

if not exist "%~dp0launch.py" goto MissingLaunch
if not exist "%~dp0VERSION" goto MissingLaunch
if not exist "%~dp0web\app.js" goto MissingLaunch
goto Ready

:FromTempZip
echo STOP — you opened FORCE-UPGRADE from inside the zip Temp folder.
echo Windows path looks like:
echo   AppData\Local\Temp\..._Paper-Trader....zip...\paper-trader
echo That Temp extract does not have a full working copy.
echo.
echo Do this exactly:
echo   1. Close this window
echo   2. Open Downloads
echo   3. Right-click Paper-Trader.zip  (not Paper-Trader ^(1^).zip if you can avoid it)
echo   4. Choose Extract All
echo   5. Extract to: Downloads\Paper-Trader
echo   6. Open Downloads\Paper-Trader\paper-trader
echo   7. Double-click FORCE-UPGRADE.bat in THAT folder
echo.
pause
exit /b 1

:MissingLaunch
echo STOP — this folder is incomplete (launch.py / VERSION / web missing).
echo Right-click the zip - Extract All - then run FORCE-UPGRADE from the extract.
pause
exit /b 1

:Ready
rem Skip broken 0-byte runtime stubs (Windows "Access denied" / can't run on PC).
rem Quote paths with spaces (Documents\Paper Trader); never store "py -3" in one var.
set "PYEXE="
set "PYCMD="
set "PYLABEL="
for %%I in ("%~dp0runtime\python.exe") do (
  if exist "%%~fI" if %%~zI GTR 10000 (
    set "PYEXE=%%~fI"
    set "PYCMD=exe"
    set "PYLABEL=%%~fI"
  )
)
if not defined PYEXE (
  where py >nul 2>&1
  if not errorlevel 1 (
    set "PYCMD=py"
    set "PYLABEL=py -3"
  )
)
if not defined PYEXE if not defined PYCMD (
  where python >nul 2>&1
  if not errorlevel 1 (
    set "PYCMD=python"
    set "PYLABEL=python"
  )
)
if not defined PYCMD (
  echo STOP - no working Python. Install Python 3 or re-extract a full Paper-Trader.zip.
  pause
  exit /b 1
)
echo Using Python: !PYLABEL!
if not exist "%USERPROFILE%\Documents" mkdir "%USERPROFILE%\Documents"

set "SEAL="
set /p SEAL=<"%~dp0VERSION"
echo This extracted pack seal is: !SEAL!
echo.
echo CLOSE now:
echo  - every Paper Trader window
echo  - every Edge tab on 127.0.0.1
echo  - any black cmd window titled Paper Trader
echo.
echo Freeing port 8765 and Paper Trader python locks...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  if not "%%P"=="0" taskkill /F /T /PID %%P >nul 2>&1
)
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '*Paper Trader*' -or $_.CommandLine -like '*Paper Trader*launch.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 3 >nul

echo Updating Documents\Paper Trader in place ^(no OLD copy folders^)...
if /I "!PYCMD!"=="exe" (
  "%PYEXE%" "%~dp0launch.py" force-upgrade > "%TEMP%\paper-trader-force-upgrade.txt" 2>&1
) else if /I "!PYCMD!"=="py" (
  py -3 "%~dp0launch.py" force-upgrade > "%TEMP%\paper-trader-force-upgrade.txt" 2>&1
) else (
  python "%~dp0launch.py" force-upgrade > "%TEMP%\paper-trader-force-upgrade.txt" 2>&1
)
set "ERR=!errorlevel!"
type "%TEMP%\paper-trader-force-upgrade.txt"
echo.
if not "!ERR!"=="0" (
  echo FORCE UPGRADE FAILED.
  echo Close all desk windows and run this again from the Extract All folder.
  pause
  exit /b 1
)

set "DEST=%USERPROFILE%\Documents\Paper Trader"
set "CHECK="
if exist "!DEST!\VERSION" set /p CHECK=<"!DEST!\VERSION"
echo.
echo Documents\Paper Trader\VERSION now:
echo !CHECK!
echo.
if /I not "!CHECK!"=="!SEAL!" (
  echo STILL NOT !SEAL! — Documents shows: !CHECK!
  echo Close the running desk so files can be replaced, then retry.
  pause
  exit /b 1
)

findstr /C:"const VERSION = \"!SEAL!\"" "!DEST!\web\app.js" >nul
if errorlevel 1 (
  echo web\app.js did not update to !SEAL!.
  pause
  exit /b 1
)

findstr /C:"data-dock=\"f401k\">Master 401k" "!DEST!\web\index.html" >nul
if errorlevel 1 (
  echo STOP — Tools still missing Master 401k. You used an OLD zip from Downloads.
  echo Delete Paper-Trader*.zip in Downloads, use Paper_Trader_2_1_4_Computer.zip, retry.
  pause
  exit /b 1
)
findstr /C:"data-dock=\"optionsdesk\">Options" "!DEST!\web\index.html" >nul
if errorlevel 1 (
  echo STOP — Tools still missing Options. Use the Computer zip and retry.
  pause
  exit /b 1
)
echo Tools tabs verified: Master 401k + Options

echo SUCCESS - Documents\Paper Trader is !CHECK!
echo Only use that folder. Ignore Downloads\Paper-Trader extracts if any remain.
> "%USERPROFILE%\Desktop\Paper Trader.bat" (
  echo @echo off
  echo cd /d "!DEST!"
  echo title Paper Trader !CHECK!
  echo call "Start-Paper-Trader.bat"
)
echo Desktop Paper Trader.bat rewritten.
echo.
echo Opening the new desk. Seal must say Paper !CHECK!
echo If you still see 1.10.40, close that old Edge tab.
echo.
start "" "!DEST!\Start-Paper-Trader.bat"
pause
exit /b 0
