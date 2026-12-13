@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader - ERASE OLD BOTS
color 0E
echo %~dp0 | find /I "\Temp\" >nul
if not errorlevel 1 (
  echo.
  echo  STOP: This folder is a Temp unzip. Erase cannot run from Temp.
  echo  Open Documents\Paper Trader\Erase-Other-Paper-Traders.bat instead.
  echo.
  pause
  exit /b 1
)
echo.
echo  ============================================================
echo   ERASE OLD BOTS - keep only the 2 most recent
echo  ============================================================
echo  Deletes:
echo    - PaperTrader-setup-* folders
echo    - Paper Trader-OLD-* folders
echo    - Downloads\Paper-Trader * extracts
echo    - every older bot install
echo  Keeps: Documents\Paper Trader + newest 2nd bot
echo  Never deletes: zip downloads, .env, Schwab tokens
echo.
echo  NOTE: Bot score learning + monthly ML hold files open.
echo  This erase STOPS those processes first, then deletes.
echo  FIRST rescues every paper_book.json ticket fill to
echo  Desktop\PT-ticket-rescue\  (before delete).
echo  CLOSE Edge tabs on 127.0.0.1 before YES.
echo.

if /I "%~1"=="YES" goto DoErase
set /p CONFIRM=Type YES to erase older bots: 
if /I not "!CONFIRM!"=="YES" (
  echo Cancelled. Nothing was erased.
  pause
  exit /b 0
)

:DoErase
echo.
echo Stopping desks...
if exist "%~dp0Stop-Paper-Trader.bat" call "%~dp0Stop-Paper-Trader.bat"
if exist "%~dp0Stop-Fibs-Lab.bat" call "%~dp0Stop-Fibs-Lab.bat"
echo.
echo Erasing now...
set "ERR=1"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch.py" erase-others
  set "ERR=!ERRORLEVEL!"
  goto After
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0launch.py" erase-others
  set "ERR=!ERRORLEVEL!"
  goto After
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0launch.py" erase-others
  set "ERR=!ERRORLEVEL!"
  goto After
)
echo Python was not found. Open this from Documents\Paper Trader after FORCE-UPGRADE.
pause
exit /b 1

:After
echo.
if not "!ERR!"=="0" (
  echo ERASE DID NOT FINISH CLEANLY ^(code !ERR!^).
  echo 1^) Desktop !!! STOP Paper Trader
  echo 2^) Close EVERY Edge tab on 127.0.0.1
  echo 3^) Run this erase again
  pause
  exit /b 1
)
echo ERASE OK.
echo Open Desktop !!! START Paper Trader.bat
echo Then Connect Schwab - paste a FRESH redirect URL - Save - Test - Market Data.
pause
exit /b 0
