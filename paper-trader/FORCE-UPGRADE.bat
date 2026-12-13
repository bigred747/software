@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader FORCE UPGRADE
echo.
echo ============================================================
echo  FORCE UPGRADE — moves old Documents\Paper Trader aside
echo  then installs THIS pack cleanly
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
timeout /t 5 >nul

set "ERR=1"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch.py" force-upgrade > "%USERPROFILE%\Documents\paper-trader-force-upgrade.txt" 2>&1
  set "ERR=!errorlevel!"
  goto UpgradeDone
)
where python >nul 2>&1
if not errorlevel 1 (
  python "%~dp0launch.py" force-upgrade > "%USERPROFILE%\Documents\paper-trader-force-upgrade.txt" 2>&1
  set "ERR=!errorlevel!"
  goto UpgradeDone
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 "%~dp0launch.py" force-upgrade > "%USERPROFILE%\Documents\paper-trader-force-upgrade.txt" 2>&1
  set "ERR=!errorlevel!"
  goto UpgradeDone
)
echo Python was not found. This pack should include runtime\python.exe.
echo Re-download the FULL Paper-Trader.zip and Extract All again.
pause
exit /b 1

:UpgradeDone
type "%USERPROFILE%\Documents\paper-trader-force-upgrade.txt"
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

echo SUCCESS — Documents\Paper Trader is !CHECK!
echo.
echo Writing loud Desktop !!! START / !!! STOP shortcuts...
if exist "!DEST!\runtime\python.exe" (
  "!DEST!\runtime\python.exe" "!DEST!\launch.py" desktop-link
) else (
  where python >nul 2>&1
  if not errorlevel 1 (
    python "!DEST!\launch.py" desktop-link
  ) else (
    py -3 "!DEST!\launch.py" desktop-link
  )
)
echo.
echo LOOK ON YOUR DESKTOP for:
echo   !!! START Paper Trader.bat
echo   !!! STOP Paper Trader.bat
echo   !!! PAPER TRADER  (folder)
echo.
echo.
echo ============================================================
echo  ERASE OLD BOTS NOW?  (you have many PaperTrader-setup-* folders)
echo  Keeps only the 2 most recent bots. Type YES to erase them.
echo ============================================================
set /p KILLBOTS=Type YES to erase old bots now: 
if /I "!KILLBOTS!"=="YES" (
  call "!DEST!\Erase-Other-Paper-Traders.bat" YES
) else (
  echo Skipped erase. Later: Desktop !!! ERASE OLD BOTS.bat
)
echo.
echo Opening the new desk. Seal must say Paper !CHECK!
echo If you still see an old seal, close that old Edge tab.
echo.
start "Paper Trader" /D "!DEST!" cmd /c "2 Open Paper Trader.bat"
echo.
echo Schwab: Connect - keep desk tab open - if Schwab window is blank click
echo   Open Schwab login in the box - paste a FRESH redirect URL - Save - Test.
echo.
pause
exit /b 0
