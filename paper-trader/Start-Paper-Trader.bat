@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader 2.0.6

set "HERE=%~dp0"
if "!HERE:~-1!"=="\" set "HERE=!HERE:~0,-1!"
set "PY=!HERE!\runtime\python.exe"

rem Unblock Mark-of-the-Web so Windows will run the bundled python.exe.
if exist "!PY!" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath '%HERE%\runtime' -Include *.exe,*.dll -Recurse -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" >nul 2>&1
)

rem Open-from-inside-zip Temp folder is incomplete — often missing runtime.
echo %~dp0 | findstr /I /C:"\Temp" | findstr /I /C:".zip." >nul
if not errorlevel 1 goto NeedFullPack

if exist "!PY!" goto RunDesk

echo.
echo This folder has no runtime\python.exe
echo Folder: !HERE!
echo Looking for the FULL Paper-Trader.zip to repair...
goto NeedFullPack

:NeedFullPack
echo.
echo ============================================================
echo  Need the FULL Paper-Trader.zip ^(with runtime\python.exe^)
echo  Do NOT open files from inside the zip. Extract All first.
echo ============================================================
echo.
set "STAGE=%USERPROFILE%\Documents\PaperTrader-setup-%RANDOM%%RANDOM%"
set "ZIP="
set "PICK=%TEMP%\paper-trader-pick-%RANDOM%.txt"
set "PAPER_TRADER_PICK=%PICK%"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$min=@(1,10,40); $best=$null; $bestKey=''; $pick=$env:PAPER_TRADER_PICK;" ^
  "$roots=@("$env:USERPROFILE\Downloads","$env:USERPROFILE\Desktop","$env:USERPROFILE\Documents");" ^
  "if ($env:OneDrive) { $roots += @("$env:OneDrive\Downloads","$env:OneDrive\Desktop","$env:OneDrive\Documents") }" ^
  "Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
  "foreach ($root in $roots) { if (-not (Test-Path -LiteralPath $root)) { continue }" ^
  "  Get-ChildItem -LiteralPath $root -Filter 'Paper-Trader*.zip' -File -ErrorAction SilentlyContinue | ForEach-Object {" ^
  "    try {" ^
  "      $z=[IO.Compression.ZipFile]::OpenRead($_.FullName);" ^
  "      $e=$z.GetEntry('paper-trader/VERSION'); if (-not $e) { $z.Dispose(); return }" ^
  "      $sr=New-Object IO.StreamReader($e.Open()); $raw=($sr.ReadToEnd()).Trim(); $sr.Close();" ^
  "      $hasRt = [bool]$z.GetEntry('paper-trader/runtime/python.exe'); $z.Dispose();" ^
  "      if (-not $hasRt) { return }" ^
  "      if ($raw -notmatch '(\d+(?:\.\d+)+)') { return }" ^
  "      $ver=@($matches[1].Split('.') | ForEach-Object {[int]$_});" ^
  "      while ($ver.Count -lt 3) { $ver += 0 }" ^
  "      $ok=$true; for ($i=0;$i -lt $min.Count;$i++){ if ($ver[$i] -lt $min[$i]){$ok=$false;break}; if ($ver[$i] -gt $min[$i]){break} }" ^
  "      if (-not $ok) { return }" ^
  "      $full = if ($_.Name -match '-slim') { 0 } else { 1 }" ^
  "      $key=('{0}.{1}.{2}|{3}|{4}' -f $ver[0],$ver[1],$ver[2],$full,$_.LastWriteTime.ToFileTimeUtc())" ^
  "      if (-not $best -or ($key -gt $bestKey)) { $best=$_.FullName; $bestKey=$key }" ^
  "    } catch { }" ^
  "  }" ^
  "}" ^
  "if (-not $best) { 'NONE' | Set-Content -LiteralPath $pick; exit 1 }" ^
  "$best | Set-Content -LiteralPath $pick; exit 0"

if errorlevel 1 goto NoZip
if not exist "%PICK%" goto NoZip
set /p ZIP=<"%PICK%"
del "%PICK%" >nul 2>&1
if not defined ZIP goto NoZip
if /I "!ZIP!"=="NONE" goto NoZip

echo Using zip:
echo   !ZIP!
if not exist "%USERPROFILE%\Documents" mkdir "%USERPROFILE%\Documents"
mkdir "%STAGE%" 2>nul
if not exist "%STAGE%\." goto BadZip

echo Unpacking FULL pack ^(includes runtime\python.exe^)...
set "PAPER_TRADER_ZIP=!ZIP!"
set "PAPER_TRADER_STAGE=%STAGE%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
  "if (Test-Path -LiteralPath $env:PAPER_TRADER_STAGE) { Remove-Item -LiteralPath $env:PAPER_TRADER_STAGE -Recurse -Force -ErrorAction SilentlyContinue };" ^
  "New-Item -ItemType Directory -Path $env:PAPER_TRADER_STAGE -Force | Out-Null;" ^
  "[IO.Compression.ZipFile]::ExtractToDirectory($env:PAPER_TRADER_ZIP, $env:PAPER_TRADER_STAGE)"
if errorlevel 1 goto BadZip

if not exist "%STAGE%\paper-trader\Start-Paper-Trader.bat" goto BadZip
if not exist "%STAGE%\paper-trader\runtime\python.exe" goto NoRuntimeInZip
if not exist "%STAGE%\paper-trader\VERSION" goto BadZip
set /p NEWSEAL=<"%STAGE%\paper-trader\VERSION"
echo Unpacked seal: !NEWSEAL!
echo !NEWSEAL! | findstr /B /C:"1.9." >nul
if not errorlevel 1 (
  echo REFUSING seal !NEWSEAL! - old desk.
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath '%STAGE%\paper-trader\runtime' -Include *.exe,*.dll -Recurse -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" >nul 2>&1
echo Desk folder:
echo   %STAGE%\paper-trader
echo Starting Paper Trader !NEWSEAL! ...
start "Paper Trader" /D "%STAGE%\paper-trader" cmd /c "Start-Paper-Trader.bat"
exit /b 0

:NoZip
echo.
echo Could not find FULL Paper-Trader*.zip ^(with runtime^) in Downloads.
echo 1. Delete old Paper-Trader.zip and Paper-Trader ^(1^).zip
echo 2. Download:
echo    https://github.com/bigred747/software/raw/paper-trader-2.0.6/Paper-Trader.zip
echo 3. Right-click - Extract All - open paper-trader\Start-Paper-Trader.bat
echo.
pause
exit /b 1

:NoRuntimeInZip
echo.
echo That zip has no runtime\python.exe - slim or incomplete download.
echo Download the FULL zip ^(about 12 MB^):
echo    https://github.com/bigred747/software/raw/paper-trader-2.0.6/Paper-Trader.zip
echo.
pause
exit /b 1

:BadZip
echo Could not unpack Paper-Trader.zip.
echo Close every Paper Trader window, then Extract All and retry.
pause
exit /b 1

:RunDesk
set "SEAL="
if exist "%~dp0VERSION" set /p SEAL=<"%~dp0VERSION"
echo Starting Paper Trader !SEAL! ...
if not defined SEAL (
  echo No VERSION file in this folder.
  goto NeedFullPack
)
echo !SEAL! | findstr /B /C:"1.9." >nul
if not errorlevel 1 (
  echo STOP - this folder is old seal !SEAL!.
  goto NeedFullPack
)

"!PY!" "%~dp0launch.py" desktop-link > "%TEMP%\paper-trader-desktop.txt" 2>&1
type "%TEMP%\paper-trader-desktop.txt" 2>nul
call :DeskLink "%~dp0"
call :MakePhone "%~dp0"

echo Leave this black window open. Edge opens the desk.
"!PY!" "%~dp0launch.py" serve
if errorlevel 1 (
  echo.
  echo Desk failed to start. Folder: %~dp0
  echo Runtime: !PY!
  if not exist "!PY!" echo runtime\python.exe is missing here.
  echo Try FORCE-UPGRADE.bat from a FULL Extract All folder.
)
pause
exit /b 0

:DeskLink
if not exist "%USERPROFILE%\Desktop" mkdir "%USERPROFILE%\Desktop" 2>nul
call :WriteLink "%USERPROFILE%\Desktop" "%~1"
call :WriteLink "%USERPROFILE%\OneDrive\Desktop" "%~1"
if defined OneDrive call :WriteLink "%OneDrive%\Desktop" "%~1"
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
