@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Paper Trader — ONE-CLICK INSTALL
cd /d "%~dp0"
echo.
echo ============================================================
echo  PAPER TRADER — ONE-CLICK INSTALL
echo ============================================================
echo.
echo  This will:
echo    1^) Find Paper-Trader.zip ^(Downloads / Desktop / this folder^)
echo    2^) Install into Documents\Paper Trader
echo    3^) Put !!! START / !!! STOP on your Desktop
echo    4^) Open the desk
echo.
echo  Close Edge tabs on 127.0.0.1 if the desk is open.
echo.

rem Soft-stop a prior desk so files can replace.
if exist "%USERPROFILE%\Documents\Paper Trader\Stop-Paper-Trader.bat" (
  echo Stopping any running desk...
  call "%USERPROFILE%\Documents\Paper Trader\Stop-Paper-Trader.bat"
)

set "PY="
if exist "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" set "PY=%USERPROFILE%\Documents\Paper Trader\runtime\python.exe"
if not defined PY if exist "%~dp0paper-trader\runtime\python.exe" set "PY=%~dp0paper-trader\runtime\python.exe"
if not defined PY if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if not defined PY (
  where python >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  where py >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  echo Python was not found.
  echo Right-click Paper-Trader.zip - Extract All - then open
  echo   paper-trader\FORCE-UPGRADE.bat
  echo from the extracted folder ^(that pack includes runtime\python.exe^).
  pause
  exit /b 1
)

set "ZIP="
if exist "%~dp0Paper-Trader.zip" set "ZIP=%~dp0Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\Downloads\Paper-Trader.zip" set "ZIP=%USERPROFILE%\Downloads\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\Desktop\Paper-Trader.zip" set "ZIP=%USERPROFILE%\Desktop\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\Documents\Paper-Trader.zip" set "ZIP=%USERPROFILE%\Documents\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\OneDrive\Downloads\Paper-Trader.zip" set "ZIP=%USERPROFILE%\OneDrive\Downloads\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\OneDrive\Desktop\Paper-Trader.zip" set "ZIP=%USERPROFILE%\OneDrive\Desktop\Paper-Trader.zip"

rem Prefer newest seal when pick_upgrade_zip is available next to this bat or in an extract.
if exist "%~dp0paper-trader\tools\pick_upgrade_zip.py" (
  for /f "delims=" %%Z in ('"%PY%" "%~dp0paper-trader\tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
)
if exist "%~dp0tools\pick_upgrade_zip.py" (
  for /f "delims=" %%Z in ('"%PY%" "%~dp0tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
)
if /I "!ZIP!"=="NONE" set "ZIP="

if not defined ZIP (
  echo Could not find Paper-Trader.zip.
  echo.
  echo Download it first:
  echo   https://github.com/bigred747/software/raw/cursor/paper-trader-zip-ed57/Paper-Trader.zip
  echo Save it in Downloads, then double-click this ONE-CLICK file again.
  pause
  exit /b 1
)

echo Using zip:
echo   !ZIP!
echo.

set "STAGE=%TEMP%\PaperTrader-install-%RANDOM%%RANDOM%"
mkdir "%STAGE%" 2>nul
if not exist "%STAGE%\." (
  echo Could not create temp install folder.
  pause
  exit /b 1
)

echo Unpacking...
"%PY%" -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2]); print('ok')" "!ZIP!" "%STAGE%" > "%TEMP%\paper-trader-oneclick-extract.txt" 2>&1
set "ERR=!errorlevel!"
type "%TEMP%\paper-trader-oneclick-extract.txt"
if not "!ERR!"=="0" goto BadZip
if not exist "%STAGE%\paper-trader\FORCE-UPGRADE.bat" goto BadZip
if not exist "%STAGE%\paper-trader\launch.py" goto BadZip

echo.
echo Installing into Documents\Paper Trader ...
call "%STAGE%\paper-trader\FORCE-UPGRADE.bat"
exit /b %errorlevel%

:BadZip
echo.
echo ONE-CLICK unpack failed.
echo Fallback: right-click Paper-Trader.zip - Extract All -
echo then open paper-trader\FORCE-UPGRADE.bat
echo.
pause
exit /b 1
