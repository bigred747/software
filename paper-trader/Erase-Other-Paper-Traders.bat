@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Paper Trader — keep only 2 copies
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
echo  Then type YES below.
echo.
echo  Keeps ONLY two desks:
echo    1) Documents\Paper Trader   (this seal)
echo    2) Documents\PaperTrader-Fibs-Lab  (Fibs Lab)
echo  Everything else (old extracts, setup folders, extra zips) is removed.
echo.
set /p CONFIRM=Type YES to erase other installs: 
if /I not "%CONFIRM%"=="YES" (
  echo Cancelled. Nothing was erased.
  pause
  exit /b 0
)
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
  echo Could not erase the other copies.
  echo If Windows said file in use: STOP the desk, close Edge, run this bat again.
  pause
  exit /b 1
)
echo.
echo Done. Only two copies should remain: Paper Trader + Fibs Lab.
echo If any locked_path lines printed, STOP the desk, close Edge, run Erase again.
echo Open Desktop\!!! START Paper Trader.bat, Connect + Test, then Market Data.
pause
exit /b 0
