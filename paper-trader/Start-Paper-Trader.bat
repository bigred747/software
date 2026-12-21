@echo off
setlocal EnableExtensions EnableDelayedExpansion
set "KEEP_SEAL=2.1.53"
cd /d "%~dp0"
title Paper Trader
echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 goto FromZip
goto Normal

:FromZip
echo Opened from zip Temp — auto-installing into Documents\Paper Trader...
echo Closing Edge tabs / python locks first...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  if not "%%P"=="0" taskkill /F /T /PID %%P >nul 2>&1
)
taskkill /F /IM python.exe >nul 2>&1
taskkill /F /IM pythonw.exe >nul 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '*Paper Trader*' -or $_.CommandLine -like '*Paper Trader*' -or $_.CommandLine -like '*paper_trader*' -or $_.CommandLine -like '*8765*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 3 >nul

call :PickPython
if errorlevel 1 (
  echo Python was not found. Right-click Paper-Trader-2.1.53.zip - Extract All - open UNLOCK-THEN-FIX.bat there.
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
>> "%TEMP%\paper-trader-pick-zip.py" echo rows = [p for r in roots if r.is_dir() for pat in ("Paper-Trader*.zip","Paper_Trader*.zip","*Paper-Trader*.zip","*Paper_Trader*.zip") for p in r.glob(pat) if p.is_file()]
>> "%TEMP%\paper-trader-pick-zip.py" echo rows = list({str(p.resolve()): p for p in rows}.values())
>> "%TEMP%\paper-trader-pick-zip.py" echo def readz(z,*names):
>> "%TEMP%\paper-trader-pick-zip.py" echo     for n in names:
>> "%TEMP%\paper-trader-pick-zip.py" echo         try: return z.read(n).decode("utf-8","ignore")
>> "%TEMP%\paper-trader-pick-zip.py" echo         except KeyError: pass
>> "%TEMP%\paper-trader-pick-zip.py" echo     return None
>> "%TEMP%\paper-trader-pick-zip.py" echo def ver(p):
>> "%TEMP%\paper-trader-pick-zip.py" echo     try:
>> "%TEMP%\paper-trader-pick-zip.py" echo         raw = readz(zipfile.ZipFile(p),"VERSION","paper-trader/VERSION") or ""
>> "%TEMP%\paper-trader-pick-zip.py" echo         m = re.search(r"(\d+(?:\.\d+)+)", raw.strip())
>> "%TEMP%\paper-trader-pick-zip.py" echo         return tuple(int(x) for x in m.group(1).split(".")) if m else (0,)
>> "%TEMP%\paper-trader-pick-zip.py" echo     except Exception:
>> "%TEMP%\paper-trader-pick-zip.py" echo         return (0,)
>> "%TEMP%\paper-trader-pick-zip.py" echo def finance(p):
>> "%TEMP%\paper-trader-pick-zip.py" echo     try:
>> "%TEMP%\paper-trader-pick-zip.py" echo         html = readz(zipfile.ZipFile(p),"web/index.html","paper-trader/web/index.html") or ""
>> "%TEMP%\paper-trader-pick-zip.py" echo         return 'data-dock="f401k"' in html and 'data-dock="optionsdesk"' in html
>> "%TEMP%\paper-trader-pick-zip.py" echo     except Exception:
>> "%TEMP%\paper-trader-pick-zip.py" echo         return False
>> "%TEMP%\paper-trader-pick-zip.py" echo if not rows: print("NONE"); raise SystemExit(1)
>> "%TEMP%\paper-trader-pick-zip.py" echo keep=(2,1,53)
>> "%TEMP%\paper-trader-pick-zip.py" echo best = max(rows, key=lambda p: (1 if ver(p)==keep else 0, 1 if finance(p) else 0, ver(p), 0 if "-slim" in p.name.lower() else 1, p.stat().st_mtime))
>> "%TEMP%\paper-trader-pick-zip.py" echo print(best)
>> "%TEMP%\paper-trader-pick-zip.py" echo v=ver(best)
>> "%TEMP%\paper-trader-pick-zip.py" echo raise SystemExit(0 if v^>=keep and finance(best) else (2 if v ^< (1,10,40) else 3))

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
  echo Delete old Paper-Trader.zip copies in Downloads, download Paper-Trader-2.1.53.zip, retry.
  pause
  exit /b 1
)
if "!PICKERR!"=="3" (
  echo Newest zip is not seal 2.1.53 with Master 401k + Options:
  echo   !ZIP!
  echo Delete EVERY Paper-Trader*.zip in Downloads, download Paper-Trader-2.1.53.zip only, retry.
  pause
  exit /b 1
)

echo Using zip:
echo   !ZIP!
rem Unpack in TEMP only — never create Documents\PaperTrader-setup-* doubles.
set "STAGE=%TEMP%\PaperTrader-install-%RANDOM%%RANDOM%"
mkdir "%STAGE%" 2>nul
if not exist "%STAGE%\." goto BadZip

echo Unpacking once into TEMP...
call :RunPy -c "import zipfile,sys;zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2]);print(sys.argv[2])" "!ZIP!" "!STAGE!" > "%TEMP%\paper-trader-extract.txt" 2>&1
if errorlevel 1 (
  type "%TEMP%\paper-trader-extract.txt"
  goto BadZip
)
rem Flat zip (VERSION at root) or nested paper-trader\VERSION both OK.
set "RUN="
if exist "!STAGE!\paper-trader\VERSION" if exist "!STAGE!\paper-trader\launch.py" set "RUN=!STAGE!\paper-trader"
if not defined RUN if exist "!STAGE!\VERSION" if exist "!STAGE!\launch.py" set "RUN=!STAGE!"
if not defined RUN goto BadZip
if not exist "!RUN!\Start-Paper-Trader.bat" goto BadZip
set /p NEWSEAL=<"!RUN!\VERSION"
echo Unpacked seal: !NEWSEAL!
if /I not "!NEWSEAL!"=="!KEEP_SEAL!" (
  echo REFUSING seal !NEWSEAL! - need 2.1.53 with Master 401k + Options.
  echo Delete old Paper-Trader*.zip in Downloads, download Paper-Trader-2.1.53.zip only.
  pause
  exit /b 1
)
set "DEST=%USERPROFILE%\Documents\Paper Trader"
echo.
echo Installing into Documents\Paper Trader only ^(one desk folder^)...
set "PY2="
for %%I in ("!RUN!\runtime\python.exe") do (
  if exist "%%~fI" if %%~zI GTR 10000 set "PY2=%%~fI"
)
if defined PY2 (
  "!PY2!" "!RUN!\launch.py" force-upgrade > "%TEMP%\paper-trader-force-upgrade.txt" 2>&1
) else (
  call :RunPy "!RUN!\launch.py" force-upgrade > "%TEMP%\paper-trader-force-upgrade.txt" 2>&1
)
set "UPERR=!errorlevel!"
type "%TEMP%\paper-trader-force-upgrade.txt"
if not "!UPERR!"=="0" (
  echo FORCE UPGRADE from zip failed.
  echo Fallback: put Paper-Trader.zip in Downloads and run 1 INSTALL Paper Trader.bat
  pause
  exit /b 1
)
rem Drop TEMP unpack so Documents is the only desk.
if exist "!STAGE!" rmdir /s /q "!STAGE!" 2>nul
if not exist "!DEST!\Start-Paper-Trader.bat" goto BadZip
echo Desk folder: !DEST!
echo Starting Paper Trader !NEWSEAL! from Documents only...
start "Paper Trader" /D "!DEST!" cmd /c "Start-Paper-Trader.bat"
exit /b 0

:AfterRescue
set "RUN="
for /f "usebackq delims=" %%L in ("%TEMP%\paper-trader-rescue.txt") do (
  if not defined RUN set "RUN=%%L"
)
if not defined RUN goto BadZip
set "DEST=%USERPROFILE%\Documents\Paper Trader"
if exist "!DEST!\Start-Paper-Trader.bat" set "RUN=!DEST!"
if not exist "!RUN!\Start-Paper-Trader.bat" goto BadZip
echo Desk folder: !RUN!
start "Paper Trader" /D "!RUN!" cmd /c "Start-Paper-Trader.bat"
exit /b 0

:NoZip
echo Could not find Paper-Trader*.zip with seal 1.10.40 or newer.
echo Download FULL Paper-Trader.zip into Downloads, Extract All, open paper-trader\FORCE-UPGRADE.bat
echo https://github.com/bigred747/software/raw/cursor/paper-trader-auto-2-0-6-9722/Paper-Trader.zip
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
  echo No VERSION file. Extract All Paper-Trader-2.1.53.zip and open 0 FIX Desk Now.bat.
  pause
  exit /b 1
)
if /I not "!SEAL!"=="!KEEP_SEAL!" (
  echo.
  echo STOP - this folder is still seal !SEAL! ^(need 2.1.53^).
  echo Your Desktop shortcut is pointing at the OLD Documents\Paper Trader.
  echo.
  echo Do this:
  echo   1. Delete EVERY Paper-Trader*.zip in Downloads
  echo   2. Download Paper-Trader-2.1.53.zip from the chat
  echo   3. Extract All
  echo   4. Double-click 0 FIX Desk Now.bat in that new folder
  echo.
  pause
  exit /b 1
)
findstr /C:"data-dock=\"f401k\">Master 401k" "%~dp0web\index.html" >nul
if errorlevel 1 (
  echo STOP - seal says 2.1.53 but Master 401k tab is missing. Wrong zip. Use chat Paper-Trader-2.1.53.zip.
  pause
  exit /b 1
)

call :PickPython
if errorlevel 1 (
  echo Python was not found. Extract All the latest zip, then open Start-Paper-Trader.bat.
  pause
  exit /b 1
)
if exist "%~dp0launch.py" (
  call :RunPy "%~dp0launch.py" desktop-link > "%TEMP%\paper-trader-desktop.txt" 2>&1
  type "%TEMP%\paper-trader-desktop.txt"
)
call :DeskLink "%~dp0"
call :MakePhone "%~dp0"
echo Freeing old desk on port 8765 if needed...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  if not "%%P"=="0" taskkill /F /PID %%P >nul 2>&1
)
timeout /t 1 >nul
echo Using Python: !PYLABEL!
call :RunPy "%~dp0launch.py" serve
goto done
echo Python was not found. Extract All the latest zip, then open Start-Paper-Trader.bat.
:done
pause
exit /b 0

:PickPython
rem Sets PYEXE (quoted path) or PYCMD=py|python. Paths with spaces must stay quoted.
set "PYEXE="
set "PYCMD="
set "PYLABEL="
for %%I in ("%~dp0runtime\python.exe") do (
  if exist "%%~fI" if %%~zI GTR 10000 (
    set "PYEXE=%%~fI"
    set "PYCMD=exe"
    set "PYLABEL=%%~fI"
  )
)
if not defined PYEXE for %%I in ("%USERPROFILE%\Documents\Paper Trader\runtime\python.exe") do (
  if exist "%%~fI" if %%~zI GTR 10000 (
    set "PYEXE=%%~fI"
    set "PYCMD=exe"
    set "PYLABEL=%%~fI"
  )
)
if not defined PYEXE (
  where py >nul 2>&1
  if not errorlevel 1 (
    set "PYCMD=py"
    set "PYLABEL=py -3"
  )
)
if not defined PYEXE if not defined PYCMD (
  where python >nul 2>&1
  if not errorlevel 1 (
    set "PYCMD=python"
    set "PYLABEL=python"
  )
)
if not defined PYCMD exit /b 1
exit /b 0

:RunPy
rem Run with a path that may contain spaces, or with py -3 / python.
if /I "!PYCMD!"=="exe" (
  "%PYEXE%" %*
  exit /b !ERRORLEVEL!
)
if /I "!PYCMD!"=="py" (
  py -3 %*
  exit /b !ERRORLEVEL!
)
python %*
exit /b !ERRORLEVEL!

:DeskLink
if not exist "%USERPROFILE%\Desktop" mkdir "%USERPROFILE%\Desktop" 2>nul
call :WriteLink "%USERPROFILE%\Desktop" "%~1"
call :WriteLink "%USERPROFILE%\OneDrive\Desktop" "%~1"
if defined OneDrive call :WriteLink "%OneDrive%\Desktop" "%~1"
if exist "%USERPROFILE%\Desktop\Paper Trader.bat" (
  echo Desktop shortcut ready: %USERPROFILE%\Desktop\Paper Trader.bat
) else (
  echo Check OneDrive Desktop for Paper Trader.bat
)
exit /b 0

:WriteLink
if not exist "%~1" mkdir "%~1" 2>nul
if not exist "%~1" exit /b 0
> "%~1\Paper Trader.bat" echo @echo off
>> "%~1\Paper Trader.bat" echo cd /d "%~2"
>> "%~1\Paper Trader.bat" echo title Paper Trader
>> "%~1\Paper Trader.bat" echo call "Start-Paper-Trader.bat"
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
