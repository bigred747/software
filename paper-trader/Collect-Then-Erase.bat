@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader - COLLECT THEN ERASE
color 0B
echo %~dp0 | find /I "\Temp\" >nul
if not errorlevel 1 (
  echo.
  echo  STOP: Temp unzip. Open Documents\Paper Trader\Collect-Then-Erase.bat
  echo.
  pause
  exit /b 1
)
echo.
echo  ============================================================
echo   NEW CLEANUP BOT — collect tickets, then erase old bots
echo  ============================================================
echo  1^) STOP desks + learners
echo  2^) COLLECT every paper_book.json ticket fill
echo      -^> Desktop\PT-ticket-rescue\
echo  3^) ERASE older bots ^(keep only the 2 most recent^)
echo  Never deletes: zip downloads, .env, Schwab tokens, PT-ticket-rescue
echo  Paper only. Live locked.
echo.
echo  CLOSE every Edge tab on 127.0.0.1 first.
echo.

if /I "%~1"=="YES" goto DoIt
set /p CONFIRM=Type YES to collect then erase older bots: 
if /I not "!CONFIRM!"=="YES" (
  echo Cancelled. Nothing was erased.
  pause
  exit /b 0
)

:DoIt
echo.
echo === STOP ===
if exist "%~dp0Stop-Paper-Trader.bat" call "%~dp0Stop-Paper-Trader.bat"
if exist "%~dp0Stop-Fibs-Lab.bat" call "%~dp0Stop-Fibs-Lab.bat"
echo.

echo === COLLECT ticket fills from EVERY bot ===
set "ERR=1"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch.py" collect-tickets
  set "ERR=!ERRORLEVEL!"
  goto AfterCollect
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0launch.py" collect-tickets
  set "ERR=!ERRORLEVEL!"
  goto AfterCollect
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0launch.py" collect-tickets
  set "ERR=!ERRORLEVEL!"
  goto AfterCollect
)
echo Python was not found. ONE-CLICK / FORCE-UPGRADE first.
pause
exit /b 1

:AfterCollect
if not "!ERR!"=="0" (
  echo COLLECT failed ^(code !ERR!^). Erase aborted so books stay.
  pause
  exit /b 1
)
echo COLLECT OK — Desktop\PT-ticket-rescue\
echo.

echo === ERASE older bots ===
set "ERR=1"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch.py" erase-others
  set "ERR=!ERRORLEVEL!"
  goto AfterErase
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0launch.py" erase-others
  set "ERR=!ERRORLEVEL!"
  goto AfterErase
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0launch.py" erase-others
  set "ERR=!ERRORLEVEL!"
  goto AfterErase
)
echo Python was not found.
pause
exit /b 1

:AfterErase
echo.
if not "!ERR!"=="0" (
  echo ERASE DID NOT FINISH CLEANLY ^(code !ERR!^).
  echo Ticket rescue is already on Desktop\PT-ticket-rescue\
  echo 1^) Desktop !!! STOP
  echo 2^) Close EVERY Edge 127.0.0.1 tab
  echo 3^) Run this again
  pause
  exit /b 1
)
color 0A
echo.
echo  ============================================================
echo   GREAT — tickets rescued + old bots erased
echo  ============================================================
echo  Kept: 2 newest bots
echo  Rescue: Desktop\PT-ticket-rescue\
echo  Next: Desktop !!! START Paper Trader.bat
echo  Paper only. Live locked.
echo.
pause
exit /b 0
