@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader
echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 goto FromZip
goto Normal

:FromZip
echo Opened from inside the zip Temp folder.
echo Finding the NEWEST Paper-Trader zip by VERSION seal...
call :FindPython
if not defined PY (
  echo.
  echo Can't open Python from this Temp zip view.
  echo Fix: right-click Paper-Trader.zip - Extract All - open Start-Paper-Trader.bat
  echo in the extracted paper-trader folder ^(FULL zip includes runtime\python.exe^).
  pause
  exit /b 1
)

rem Full modern Temp pack can rescue itself.
if exist "%~dp0launch.py" if exist "%~dp0VERSION" if exist "%~dp0paper_trader\__init__.py" (
  set /p TEMPSEAL=<"%~dp0VERSION"
  echo Temp pack seal: !TEMPSEAL!
  echo !TEMPSEAL! | findstr /B /C:"1.9." >nul
  if errorlevel 1 (
    call :RunPy "%~dp0launch.py" rescue > "%TEMP%\paper-trader-rescue.txt" 2>&1
    if not errorlevel 1 (
      type "%TEMP%\paper-trader-rescue.txt"
      goto AfterRescue
    )
  ) else (
    echo Temp pack !TEMPSEAL! is ancient - ignoring it.
  )
)

rem Build a tiny picker in TEMP so we do not need tools\ from the incomplete zip Temp.
> "%TEMP%\paper-trader-pick-zip.py" echo import os, re, sys, zipfile
>> "%TEMP%\paper-trader-pick-zip.py" echo from pathlib import Path
>> "%TEMP%\paper-trader-pick-zip.py" echo home = Path.home()
>> "%TEMP%\paper-trader-pick-zip.py" echo roots = [home/"Downloads", home/"Desktop", home/"Documents"]
>> "%TEMP%\paper-trader-pick-zip.py" echo od = os.environ.get("OneDrive")
>> "%TEMP%\paper-trader-pick-zip.py" echo roots += [Path(od)/x for x in ("Downloads","Desktop","Documents")] if od else []
>> "%TEMP%\paper-trader-pick-zip.py" echo rows = [p for r in roots if r.is_dir() for p in r.glob("Paper-Trader*.zip") if p.is_file()]
>> "%TEMP%\paper-trader-pick-zip.py" echo def ver(p):
>> "%TEMP%\paper-trader-pick-zip.py" echo     try:
>> "%TEMP%\paper-trader-pick-zip.py" echo         raw = zipfile.ZipFile(p).read("paper-trader/VERSION").decode("utf-8", "ignore").strip()
>> "%TEMP%\paper-trader-pick-zip.py" echo         m = re.search(r"(\d+(?:\.\d+)+)", raw)
>> "%TEMP%\paper-trader-pick-zip.py" echo         return tuple(int(x) for x in m.group(1).split(".")) if m else (0,)
>> "%TEMP%\paper-trader-pick-zip.py" echo     except Exception:
>> "%TEMP%\paper-trader-pick-zip.py" echo         return (0,)
>> "%TEMP%\paper-trader-pick-zip.py" echo if not rows: print("NONE"); raise SystemExit(1)
>> "%TEMP%\paper-trader-pick-zip.py" echo best = max(rows, key=lambda p: (ver(p), 0 if "-slim" in p.name.lower() else 1, p.stat().st_mtime))
>> "%TEMP%\paper-trader-pick-zip.py" echo print(best)
>> "%TEMP%\paper-trader-pick-zip.py" echo raise SystemExit(0 if ver(best) ^>= (1, 10, 40) else 2)

if exist "%~dp0tools\pick_upgrade_zip.py" (
  call :RunPy "%~dp0tools\pick_upgrade_zip.py" > "%TEMP%\paper-trader-pick.txt" 2> "%TEMP%\paper-trader-pick-err.txt"
) else (
  call :RunPy "%TEMP%\paper-trader-pick-zip.py" > "%TEMP%\paper-trader-pick.txt" 2> "%TEMP%\paper-trader-pick-err.txt"
)
set "PICKERR=!errorlevel!"
set "ZIP="
set /p ZIP=<"%TEMP%\paper-trader-pick.txt"

if not defined ZIP goto NoZip
if /I "!ZIP!"=="NONE" goto NoZip
if "!PICKERR!"=="1" goto NoZip
if "!PICKERR!"=="2" (
  echo Newest zip found is too old ^(need seal 1.10.40+^):
  echo   !ZIP!
  echo Delete old Paper-Trader.zip copies in Downloads, download the latest, retry.
  pause
  exit /b 1
)

echo Using zip:
echo   !ZIP!
if not exist "%USERPROFILE%\Documents" mkdir "%USERPROFILE%\Documents"
set "STAGE=%USERPROFILE%\Documents\PaperTrader-setup-%RANDOM%%RANDOM%"
mkdir "%STAGE%" 2>nul
if not exist "%STAGE%\." goto BadZip

echo Unpacking full pack...
call :RunPy -c "import zipfile,sys;zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2]);print(sys.argv[2])" "!ZIP!" "!STAGE!" > "%TEMP%\paper-trader-extract.txt" 2>&1
if errorlevel 1 (
  type "%TEMP%\paper-trader-extract.txt"
  goto BadZip
)
if not exist "!STAGE!\paper-trader\Start-Paper-Trader.bat" goto BadZip
if not exist "!STAGE!\paper-trader\launch.py" goto BadZip
if not exist "!STAGE!\paper-trader\VERSION" goto BadZip
set /p NEWSEAL=<"!STAGE!\paper-trader\VERSION"
echo Unpacked seal: !NEWSEAL!
echo !NEWSEAL! | findstr /B /C:"1.9." >nul
if not errorlevel 1 (
  echo REFUSING seal !NEWSEAL! - that is the old desk.
  echo Download the latest zip and delete old Paper-Trader.zip files in Downloads.
  pause
  exit /b 1
)

set "RUN=!STAGE!\paper-trader"
if exist "!RUN!\runtime\python.exe" (
  "!RUN!\runtime\python.exe" -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=!RUN!\runtime\python.exe"
    set "PYARG="
  )
)
call :RunPy "!RUN!\launch.py" desktop-link > "%TEMP%\paper-trader-desktop.txt" 2>&1
type "%TEMP%\paper-trader-desktop.txt"
echo Desk folder: !RUN!
echo Starting Paper Trader !NEWSEAL! ...
start "Paper Trader" /D "!RUN!" cmd /c "Start-Paper-Trader.bat"
exit /b 0

:AfterRescue
set "RUN="
for /f "usebackq delims=" %%L in ("%TEMP%\paper-trader-rescue.txt") do (
  if not defined RUN set "RUN=%%L"
)
if not defined RUN goto BadZip
if not exist "!RUN!\Start-Paper-Trader.bat" goto BadZip
echo Desk folder: !RUN!
start "Paper Trader" /D "!RUN!" cmd /c "Start-Paper-Trader.bat"
exit /b 0

:NoZip
echo Could not find Paper-Trader*.zip with seal 1.10.40 or newer ^(2.0.6 preferred^).
echo Download FULL Paper-Trader.zip into Downloads, Extract All, open paper-trader\Start-Paper-Trader.bat
echo https://github.com/bigred747/software/raw/paper-trader-2.0.6/Paper-Trader.zip
pause
exit /b 1

:BadZip
echo Could not unpack a modern Paper Trader.
echo Right-click the NEW zip - Extract All - open Start-Paper-Trader.bat in paper-trader.
pause
exit /b 1

:Normal
set "SEAL="
if exist "%~dp0VERSION" set /p SEAL=<"%~dp0VERSION"
echo Starting Paper Trader !SEAL! ...
if not defined SEAL (
  echo No VERSION file. Extract All the latest zip and open that Start-Paper-Trader.bat.
  pause
  exit /b 1
)
echo !SEAL! | findstr /B /C:"1.9." >nul
if not errorlevel 1 (
  echo.
  echo STOP - this folder is seal !SEAL! ^(old 1.9 desk^).
  echo Your good builds were 1.10.40 / 1.10.51+.
  echo Download the latest zip, Extract All, open that Start-Paper-Trader.bat.
  pause
  exit /b 1
)

call :FindPython
if not defined PY goto NoPythonNormal
if exist "%~dp0launch.py" (
  call :RunPy "%~dp0launch.py" desktop-link > "%TEMP%\paper-trader-desktop.txt" 2>&1
  type "%TEMP%\paper-trader-desktop.txt"
)
call :DeskLink "%~dp0"
call :MakePhone "%~dp0"
echo Leave this window open. If 8765 is busy, this copy uses 8775.
call :RunPy "%~dp0launch.py" serve
goto done

:NoPythonNormal
echo.
echo ============================================================
echo  Can't open Python — no working runtime in this folder.
echo ============================================================
echo.
echo Fix steps:
echo  1. Use FULL Paper-Trader.zip ^(not slim^).
echo  2. Extract All to a local folder ^(not OneDrive online-only^).
echo  3. Confirm paper-trader\runtime\python.exe exists.
echo  4. If on OneDrive: right-click runtime - Always keep on this device.
echo  5. Or install Python 3 from python.org / use: py -3 launch.py serve
echo.
echo Do NOT run FORCE-UPGRADE if you want Documents\Paper Trader left alone.
echo.
pause
exit /b 1

:done
pause
exit /b 0

:RunPy
if defined PYARG (
  %PY% %PYARG% %*
) else (
  "%PY%" %*
)
exit /b %errorlevel%

:FindPython
set "PY="
set "PYARG="
set "HERE=%~dp0"
if "!HERE:~-1!"=="\" set "HERE=!HERE:~0,-1!"
if exist "!HERE!\runtime\python.exe" (
  "!HERE!\runtime\python.exe" -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=!HERE!\runtime\python.exe"
    exit /b 0
  )
  echo runtime\python.exe present but failed to start ^(OneDrive placeholder or bad _pth?^).
  if exist "!HERE!\runtime\python313._pth" (
    findstr /I /C:"import site" "!HERE!\runtime\python313._pth" >nul
    if errorlevel 1 echo WARNING: python313._pth needs a line: import site
  ) else (
    echo WARNING: missing runtime\python313._pth
  )
)
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=py"
    set "PYARG=-3"
    exit /b 0
  )
)
where python >nul 2>&1
if not errorlevel 1 (
  python -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=python"
    exit /b 0
  )
)
rem Last resort: Documents desk runtime ^(read-only use; does not modify that desk^)
if exist "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" (
  "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PY=%USERPROFILE%\Documents\Paper Trader\runtime\python.exe"
    echo Using Documents desk runtime to start THIS folder ^(Documents files not changed^).
    exit /b 0
  )
)
exit /b 1

:DeskLink
rem Main Documents desk keeps "Paper Trader.bat"; side extracts get Side shortcut only.
set "LINKNAME=Paper Trader Side.bat"
set "NORM=%~1"
if /I "!NORM!"=="%USERPROFILE%\Documents\Paper Trader\" set "LINKNAME=Paper Trader.bat"
if /I "!NORM!"=="%USERPROFILE%\Documents\Paper Trader" set "LINKNAME=Paper Trader.bat"
if not exist "%USERPROFILE%\Desktop" mkdir "%USERPROFILE%\Desktop" 2>nul
call :WriteLink "%USERPROFILE%\Desktop" "%~1" "!LINKNAME!"
call :WriteLink "%USERPROFILE%\OneDrive\Desktop" "%~1" "!LINKNAME!"
if defined OneDrive call :WriteLink "%OneDrive%\Desktop" "%~1" "!LINKNAME!"
echo Desktop shortcut: !LINKNAME!
exit /b 0

:WriteLink
if not exist "%~1" mkdir "%~1" 2>nul
if not exist "%~1" exit /b 0
> "%~1\%~3" echo @echo off
>> "%~1\%~3" echo cd /d "%~2"
>> "%~1\%~3" echo title Paper Trader
>> "%~1\%~3" echo call "Start-Paper-Trader.bat"
exit /b 0

:MakePhone
set "PHONE=%USERPROFILE%\Documents\iPhone"
if not exist "%USERPROFILE%\Documents" mkdir "%USERPROFILE%\Documents"
if not exist "%PHONE%" mkdir "%PHONE%"
set "SRC=%~1"
if "!SRC:~-1!"=="\" set "SRC=!SRC:~0,-1!"
if exist "%SRC%\iphone\PaperTrader.html" copy /y "%SRC%\iphone\PaperTrader.html" "%PHONE%\PaperTrader.html" >nul
if exist "%SRC%\iphone\README.txt" copy /y "%SRC%\iphone\README.txt" "%PHONE%\README.txt" >nul
exit /b 0
