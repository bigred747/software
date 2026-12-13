@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader - COLLECT ALL TICKET FILLS
color 0B
echo.
echo  ============================================================
echo   COLLECT ticket buys/sells from EVERY bot on this PC
echo  ============================================================
echo  Scans Documents / Desktop / Downloads / OneDrive for
echo  paper_book.json in every Paper Trader install.
echo  Writes Desktop\PT-ticket-rescue\
echo    - ALL-TICKET-FILLS-*.txt  (Denver times)
echo    - ALL-TICKET-FILLS-*.json
echo    - books-*\  (raw paper_book copies)
echo  Paper only. Live locked. Never touches a broker.
echo.

set "ERR=1"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch.py" collect-tickets
  set "ERR=!ERRORLEVEL!"
  goto After
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0launch.py" collect-tickets
  set "ERR=!ERRORLEVEL!"
  goto After
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0launch.py" collect-tickets
  set "ERR=!ERRORLEVEL!"
  goto After
)
echo Python was not found. Open this from Documents\Paper Trader after ONE-CLICK.
pause
exit /b 1

:After
echo.
if not "!ERR!"=="0" (
  echo COLLECT failed ^(code !ERR!^).
  pause
  exit /b 1
)
echo COLLECT OK — open Desktop\PT-ticket-rescue\
echo.
pause
exit /b 0
