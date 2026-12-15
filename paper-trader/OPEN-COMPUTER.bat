@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Paper Trader — open computer desk
cd /d "%~dp0"

rem Side-by-side safe: ALWAYS open THIS extract folder.
rem Do not redirect to Documents\Paper Trader (leave the running desk alone).
set "HERE=%~dp0"
if "!HERE:~-1!"=="\" set "HERE=!HERE:~0,-1!"

set "SEAL="
if exist "%HERE%\VERSION" set /p SEAL=<"%HERE%\VERSION"
echo Opening THIS folder (side-by-side safe). Seal: !SEAL!
echo Folder: !HERE!
if not exist "%HERE%\launch.py" (
  echo No launch.py here. Right-click FULL Paper-Trader.zip - Extract All -
  echo then open OPEN-COMPUTER.bat inside the paper-trader folder.
  pause
  exit /b 1
)

rem Desktop Side shortcut only — never overwrite Paper Trader.bat for the main desk.
if not exist "%USERPROFILE%\Desktop" mkdir "%USERPROFILE%\Desktop" 2>nul
> "%USERPROFILE%\Desktop\Paper Trader Side.bat" (
  echo @echo off
  echo cd /d "!HERE!"
  echo title Paper Trader Side
  echo call "OPEN-COMPUTER.bat"
)

echo Leave this black window open. Edge opens the desk.
echo If 8765 is busy, this copy uses 8775 automatically.
echo Your Documents\Paper Trader desk and .env are not touched.
echo.

call :FindPython
if not defined PY goto NoPython

call :RunPy "%HERE%\launch.py" serve
goto done

:RunPy
rem %PY% is an absolute python.exe, or "py"/"python" with optional PYARG=-3
if defined PYARG (
  %PY% %PYARG% %*
) else (
  "%PY%" %*
)
exit /b %errorlevel%

:FindPython
set "PY="
set "PYARG="
rem 1) Bundled embeddable runtime next to this bat (quoted path; spaces/OneDrive OK)
if exist "%HERE%\runtime\python.exe" (
  "%HERE%\runtime\python.exe" -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=%HERE%\runtime\python.exe"
    echo Using bundled runtime: !PY!
    exit /b 0
  )
  echo Found runtime\python.exe but it would not start.
  echo If this folder is on OneDrive, right-click runtime - Always keep on this device.
  echo Checking python313._pth for "import site"...
  if exist "%HERE%\runtime\python313._pth" (
    findstr /I /C:"import site" "%HERE%\runtime\python313._pth" >nul
    if errorlevel 1 (
      echo WARNING: python313._pth is missing "import site" — embeddable Python needs it.
    )
  ) else (
    echo WARNING: runtime\python313._pth is missing.
  )
)
rem 2) py launcher
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=py"
    set "PYARG=-3"
    echo Using py launcher.
    exit /b 0
  )
)
rem 3) python on PATH (skip broken Microsoft Store stub when possible)
where python >nul 2>&1
if not errorlevel 1 (
  python -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=python"
    echo Using python on PATH.
    exit /b 0
  )
)
exit /b 1

:NoPython
echo.
echo ============================================================
echo  Can't open Python — Paper Trader has no working runtime.
echo ============================================================
echo.
echo Fix steps:
echo  1. Use the FULL Paper-Trader.zip ^(not the slim zip^).
echo  2. Right-click the zip - Extract All - pick a local folder
echo     ^(not OneDrive "online only"; Desktop or Documents\PaperTrader-side is fine^).
echo  3. Open the extracted paper-trader folder.
echo  4. Confirm runtime\python.exe is there ^(about 100 KB+^).
echo  5. Double-click OPEN-COMPUTER.bat again.
echo.
echo Optional: install Python 3 from python.org and retry, or run:
echo   py -3 launch.py serve
echo.
echo Do NOT run FORCE-UPGRADE.bat if you want to keep your current
echo Documents\Paper Trader desk untouched.
echo.
pause
exit /b 1

:done
pause
exit /b 0
