@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Paper Trader ONE-CLICK INSTALL
echo.
echo ============================================================
echo  Paper Trader — one-click install
echo ============================================================
echo.
echo Close every Paper Trader window and black cmd desk window.
echo.

set "ZIP="
set "PY="
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if not defined PY if exist "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" set "PY=%USERPROFILE%\Documents\Paper Trader\runtime\python.exe"

rem Prefer PowerShell zip pick — no system Python required.
set "PICK=%TEMP%\paper-trader-install-pick-%RANDOM%.txt"
set "PAPER_TRADER_PICK=%PICK%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; $pick=$env:PAPER_TRADER_PICK; $best=$null; $bestKey='';" ^
  "$roots=@("$env:USERPROFILE\Downloads","$env:USERPROFILE\Desktop","$env:USERPROFILE\Documents");" ^
  "if ($env:OneDrive) { $roots += @("$env:OneDrive\Downloads","$env:OneDrive\Desktop","$env:OneDrive\Documents") }" ^
  "Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
  "foreach ($root in $roots) { if (-not (Test-Path -LiteralPath $root)) { continue }" ^
  "  Get-ChildItem -LiteralPath $root -Filter 'Paper-Trader*.zip' -File -ErrorAction SilentlyContinue | ForEach-Object {" ^
  "    try {" ^
  "      $z=[IO.Compression.ZipFile]::OpenRead($_.FullName);" ^
  "      $e=$z.GetEntry('paper-trader/VERSION'); if (-not $e) { $z.Dispose(); return }" ^
  "      $sr=New-Object IO.StreamReader($e.Open()); $raw=($sr.ReadToEnd()).Trim(); $sr.Close();" ^
  "      $hasRt=[bool]$z.GetEntry('paper-trader/runtime/python.exe'); $z.Dispose();" ^
  "      if (-not $hasRt) { return }" ^
  "      if ($raw -notmatch '(\d+(?:\.\d+)+)') { return }" ^
  "      $ver=@($matches[1].Split('.') | ForEach-Object {[int]$_}); while ($ver.Count -lt 3) { $ver += 0 }" ^
  "      $full = if ($_.Name -match '-slim') { 0 } else { 1 }" ^
  "      $key=('{0}.{1}.{2}|{3}|{4}' -f $ver[0],$ver[1],$ver[2],$full,$_.LastWriteTime.ToFileTimeUtc())" ^
  "      if (-not $best -or ($key -gt $bestKey)) { $best=$_.FullName; $bestKey=$key }" ^
  "    } catch { }" ^
  "  }" ^
  "}" ^
  "if (-not $best) { 'NONE' | Set-Content -LiteralPath $pick; exit 1 }" ^
  "$best | Set-Content -LiteralPath $pick; exit 0" >nul 2>&1

if exist "%PICK%" (
  set /p ZIP=<"%PICK%"
  del "%PICK%" >nul 2>&1
)
if not defined ZIP if defined PY if exist "%~dp0tools\pick_upgrade_zip.py" (
  for /f "delims=" %%Z in ('"%PY%" "%~dp0tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
)
if not defined ZIP if exist "%USERPROFILE%\Downloads\Paper-Trader.zip" set "ZIP=%USERPROFILE%\Downloads\Paper-Trader.zip"
if not defined ZIP if exist "%~dp0..\Paper-Trader.zip" set "ZIP=%~dp0..\Paper-Trader.zip"
if not defined ZIP goto NoZip
if /I "!ZIP!"=="NONE" goto NoZip

echo Using zip:
echo   !ZIP!
echo.

set "STAGE=%TEMP%\PaperTrader-install-%RANDOM%%RANDOM%"
mkdir "%STAGE%" 2>nul
if not exist "%STAGE%\." goto BadStage

echo Unpacking FULL pack...
set "PAPER_TRADER_ZIP=!ZIP!"
set "PAPER_TRADER_STAGE=%STAGE%"
if defined PY if exist "%~dp0tools\extract_zip.py" (
  "%PY%" "%~dp0tools\extract_zip.py" "!ZIP!" "%STAGE%" > "%TEMP%\paper-trader-extract.txt" 2>&1
  set "ERR=!errorlevel!"
  type "%TEMP%\paper-trader-extract.txt"
  if not "!ERR!"=="0" goto TryPsExtract
  goto AfterExtract
)

:TryPsExtract
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
  "if (Test-Path -LiteralPath $env:PAPER_TRADER_STAGE) { Remove-Item -LiteralPath $env:PAPER_TRADER_STAGE -Recurse -Force -ErrorAction SilentlyContinue };" ^
  "New-Item -ItemType Directory -Path $env:PAPER_TRADER_STAGE -Force | Out-Null;" ^
  "[IO.Compression.ZipFile]::ExtractToDirectory($env:PAPER_TRADER_ZIP, $env:PAPER_TRADER_STAGE)"
if errorlevel 1 goto BadZip

:AfterExtract
if not exist "%STAGE%\paper-trader\launch.py" goto BadZip
if not exist "%STAGE%\paper-trader\FORCE-UPGRADE.bat" goto BadZip
if not exist "%STAGE%\paper-trader\runtime\python.exe" goto NoRuntime

echo.
echo Installing into Documents\Paper Trader ...
call "%STAGE%\paper-trader\FORCE-UPGRADE.bat"
exit /b %errorlevel%

:NoZip
echo Could not find FULL Paper-Trader.zip in Downloads.
echo Save the zip to Downloads, then double-click this INSTALL file again.
echo https://github.com/bigred747/software/raw/paper-trader-2.0.6/Paper-Trader.zip
pause
exit /b 1

:BadStage
echo Could not create a temp install folder.
pause
exit /b 1

:NoRuntime
echo That zip has no runtime\python.exe. Download the FULL pack, not slim.
echo https://github.com/bigred747/software/raw/paper-trader-2.0.6/Paper-Trader.zip
pause
exit /b 1

:BadZip
echo.
echo ONE-CLICK unpack failed.
echo Fallback: right-click Paper-Trader.zip - Extract All -
echo then open paper-trader and run FORCE-UPGRADE.bat
echo.
pause
exit /b 1
