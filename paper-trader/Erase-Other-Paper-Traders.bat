@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Paper Trader — erase old bots (keep 2 newest)
echo %~dp0 | find /I "\Temp\" >nul
if not errorlevel 1 (
  echo.
  echo  STOP: This folder is a Temp unzip. Erase cannot run from Temp.
  echo  Fix:
  echo    1^) Close this window
  echo    2^) Right-click Paper-Trader.zip - Extract All to Documents
  echo    3^) Run FORCE-UPGRADE.bat from that extracted folder
  echo    4^) Open Documents\Paper Trader and run Erase-Other-Paper-Traders.bat there
  echo.
  pause
  exit /b 1
)
echo.
echo  BEFORE ERASE:
echo    1^) Desktop !!! STOP Paper Trader.bat  (and Fibs Lab Stop if open)
echo    2^) Close every Edge desk tab on 127.0.0.1
echo    3^) Close other black Paper Trader windows
echo.
echo  Keeps ONLY the 2 most recent Paper Trader bots (by VERSION).
echo  Deletes older bot folders + PaperTrader-setup-* staging folders.
echo  Does NOT delete zip downloads, .env, tokens, or other files.
echo.

if /I "%~1"=="YES" goto DoErase
set /p CONFIRM=Type YES to erase older bots: 
if /I not "%CONFIRM%"=="YES" (
  echo Cancelled. Nothing was erased.
  pause
  exit /b 0
)

:DoErase
echo Stopping desks first...
if exist "%~dp0Stop-Paper-Trader.bat" call "%~dp0Stop-Paper-Trader.bat"
if exist "%~dp0Stop-Fibs-Lab.bat" call "%~dp0Stop-Fibs-Lab.bat"
echo.
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0launch.py" erase-others
  goto After
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0launch.py" erase-others
  goto After
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0launch.py" erase-others
  goto After
)
echo Python was not found. Open this from Documents\Paper Trader after 1 Allow.
pause
exit /b 1

:After
if errorlevel 1 (
  echo Could not erase the older bots.
  echo If Windows said file in use: STOP the desk, close Edge, run this bat again.
  pause
  exit /b 1
)
echo.
echo Done. Only the 2 most recent bots should remain.
echo If any locked_path lines printed, STOP the desk, close Edge, run Erase again.
echo Open Desktop\!!! START Paper Trader.bat, Connect + Test, then Market Data.
pause
exit /b 0
