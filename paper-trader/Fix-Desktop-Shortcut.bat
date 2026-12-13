@echo off
setlocal EnableExtensions
title Paper Trader - LOUD desktop Start + Stop
color 0A
set "DESK=%USERPROFILE%\Documents\Paper Trader"
if not exist "%DESK%\launch.py" (
  echo Documents\Paper Trader is missing.
  echo Download the FULL Paper-Trader.zip, Extract All, run FORCE-UPGRADE.bat once.
  pause
  exit /b 1
)
echo.
echo  Writing LOUD Desktop controls for:
echo  %DESK%
echo.
if exist "%DESK%\runtime\python.exe" (
  "%DESK%\runtime\python.exe" "%DESK%\launch.py" desktop-link
  goto After
)
where python >nul 2>&1
if not errorlevel 1 (
  python "%DESK%\launch.py" desktop-link
  goto After
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 "%DESK%\launch.py" desktop-link
  goto After
)
echo Python was not found. Open Documents\Paper Trader after FORCE-UPGRADE.
pause
exit /b 1

:After
echo.
echo  LOOK ON YOUR DESKTOP for:
echo    !!! BLINKS - PAPER TRADER.html   (opens and blinks)
echo    !!! PAPER TRADER                 (folder)
echo    !!! START Paper Trader.bat
echo    !!! STOP Paper Trader.bat
echo    !!! ERASE OLD BOTS.bat           (type YES - keeps 2 newest)
echo.
for %%I in (1 2 3) do (
  color 0A
  ping -n 1 127.0.0.1 >nul
  color 2F
  ping -n 1 127.0.0.1 >nul
)
color 0A
if exist "%USERPROFILE%\Desktop\!!! BLINKS - PAPER TRADER.html" (
  start "" "%USERPROFILE%\Desktop\!!! BLINKS - PAPER TRADER.html"
) else if exist "%USERPROFILE%\OneDrive\Desktop\!!! BLINKS - PAPER TRADER.html" (
  start "" "%USERPROFILE%\OneDrive\Desktop\!!! BLINKS - PAPER TRADER.html"
)
echo  Beacon opened - it blinks a couple times so you can find Start/Stop.
echo.
pause
exit /b 0
