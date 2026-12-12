@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Paper Trader — keep only 2 copies
echo.
echo  OPTIONAL: erase other Paper Trader installs
echo  Keeps ONLY two desks:
echo    1) Documents\Paper Trader   (this seal)
echo    2) Documents\PaperTrader-Fibs-Lab  (Fibs Lab)
echo  Everything else (old extracts, setup folders, extra zips) is removed.
echo  Open / Start never erases anything — this bat is opt-in only.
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
  pause
  exit /b 1
)
echo.
echo Done. Only two copies should remain: Paper Trader + Fibs Lab.
echo Open Paper Trader.bat on the desktop, then Connect + Test for Schwab.
pause
exit /b 0
