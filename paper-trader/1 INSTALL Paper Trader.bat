@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Paper Trader ONE-CLICK INSTALL
cd /d "%~dp0"
echo.
echo ============================================================
echo  PAPER TRADER - ONE-CLICK INSTALL
echo ============================================================
echo.
echo  This will:
echo    1^) Find Paper-Trader.zip ^(Downloads / Desktop / this folder^)
echo    2^) Install into Documents\Paper Trader
echo    3^) Put loud START / STOP shortcuts on your Desktop
echo    4^) Open the desk
echo.
echo  Close Edge tabs on 127.0.0.1 if the desk is open.
echo.

if exist "%USERPROFILE%\Documents\Paper Trader\Stop-Paper-Trader.bat" (
  echo Stopping any running desk...
  call "%USERPROFILE%\Documents\Paper Trader\Stop-Paper-Trader.bat"
)

set "ZIP="
if exist "%~dp0Paper-Trader.zip" set "ZIP=%~dp0Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\Downloads\Paper-Trader.zip" set "ZIP=%USERPROFILE%\Downloads\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\Desktop\Paper-Trader.zip" set "ZIP=%USERPROFILE%\Desktop\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\Documents\Paper-Trader.zip" set "ZIP=%USERPROFILE%\Documents\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\OneDrive\Downloads\Paper-Trader.zip" set "ZIP=%USERPROFILE%\OneDrive\Downloads\Paper-Trader.zip"
if not defined ZIP if exist "%USERPROFILE%\OneDrive\Desktop\Paper-Trader.zip" set "ZIP=%USERPROFILE%\OneDrive\Desktop\Paper-Trader.zip"

rem Prefer newest seal when a Python is already available.
call :PickZip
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

echo Unpacking into:
echo   !STAGE!
echo.

set "EXTRACT_OK=0"
call :ExtractZip "!ZIP!" "!STAGE!"
if "!EXTRACT_OK!"=="1" goto Unpacked

echo.
echo ONE-CLICK unpack failed after extract attempts.
echo Temp folder was:
echo   !STAGE!
dir /b "!STAGE!" 2>nul
echo.
echo FIX:
echo   1^) Delete old Downloads\Paper-Trader.zip copies
echo   2^) Download a FRESH zip from the link above
echo   3^) Right-click zip - Extract All - to Downloads\Paper-Trader
echo   4^) Open Downloads\Paper-Trader\paper-trader
echo   5^) Double-click FORCE-UPGRADE.bat
echo.
pause
exit /b 1

:Unpacked
set "PACK="
if exist "!STAGE!\paper-trader\FORCE-UPGRADE.bat" set "PACK=!STAGE!\paper-trader"
if not defined PACK if exist "!STAGE!\FORCE-UPGRADE.bat" set "PACK=!STAGE!"
if not defined PACK (
  for /f "delims=" %%F in ('dir /s /b "!STAGE!\FORCE-UPGRADE.bat" 2^>nul') do (
    if not defined PACK set "PACK=%%~dpF"
  )
)
if defined PACK if "!PACK:~-1!"=="\" set "PACK=!PACK:~0,-1!"

if not defined PACK goto FailPack
if not exist "!PACK!\FORCE-UPGRADE.bat" goto FailPack
if not exist "!PACK!\launch.py" goto FailPack

echo.
echo Pack folder:
echo   !PACK!
if exist "!PACK!\VERSION" (
  set /p SEAL=<"!PACK!\VERSION"
  echo Seal in zip: !SEAL!
)
echo.
echo Installing into Documents\Paper Trader ...
call "!PACK!\FORCE-UPGRADE.bat"
exit /b %errorlevel%

:FailPack
echo Could not find FORCE-UPGRADE.bat after unpack.
dir /s /b "!STAGE!\FORCE-UPGRADE.bat" 2>nul
pause
exit /b 1

:PickZip
if exist "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" if exist "%USERPROFILE%\Documents\Paper Trader\tools\pick_upgrade_zip.py" (
  for /f "delims=" %%Z in ('"%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" "%USERPROFILE%\Documents\Paper Trader\tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
  exit /b 0
)
if exist "%~dp0paper-trader\tools\pick_upgrade_zip.py" if exist "%~dp0paper-trader\runtime\python.exe" (
  for /f "delims=" %%Z in ('"%~dp0paper-trader\runtime\python.exe" "%~dp0paper-trader\tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
  exit /b 0
)
if exist "%~dp0tools\pick_upgrade_zip.py" if exist "%~dp0runtime\python.exe" (
  for /f "delims=" %%Z in ('"%~dp0runtime\python.exe" "%~dp0tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
  exit /b 0
)
where python >nul 2>&1
if not errorlevel 1 (
  if exist "%~dp0tools\pick_upgrade_zip.py" for /f "delims=" %%Z in ('python "%~dp0tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
  if exist "%~dp0paper-trader\tools\pick_upgrade_zip.py" for /f "delims=" %%Z in ('python "%~dp0paper-trader\tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
  exit /b 0
)
where py >nul 2>&1
if not errorlevel 1 (
  if exist "%~dp0tools\pick_upgrade_zip.py" for /f "delims=" %%Z in ('py -3 "%~dp0tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
  if exist "%~dp0paper-trader\tools\pick_upgrade_zip.py" for /f "delims=" %%Z in ('py -3 "%~dp0paper-trader\tools\pick_upgrade_zip.py" 2^>nul') do set "ZIP=%%Z"
)
exit /b 0

:ExtractZip
set "EXTRACT_OK=0"
set "EZIP=%~1"
set "ESTAGE=%~2"
rem 1) Windows tar (no Python needed) — works on Win10/11.
where tar >nul 2>&1
if not errorlevel 1 (
  tar -xf "!EZIP!" -C "!ESTAGE!" > "%TEMP%\paper-trader-oneclick-extract.txt" 2>&1
  if not errorlevel 1 set "EXTRACT_OK=1"
)
if "!EXTRACT_OK!"=="1" (
  type "%TEMP%\paper-trader-oneclick-extract.txt" 2>nul
  echo ok
  exit /b 0
)
rem 2) Existing desk / pack runtime python + extract_zip.py
if exist "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" if exist "%USERPROFILE%\Documents\Paper Trader\tools\extract_zip.py" (
  "%USERPROFILE%\Documents\Paper Trader\runtime\python.exe" "%USERPROFILE%\Documents\Paper Trader\tools\extract_zip.py" "!EZIP!" "!ESTAGE!" > "%TEMP%\paper-trader-oneclick-extract.txt" 2>&1
  if not errorlevel 1 set "EXTRACT_OK=1"
)
if "!EXTRACT_OK!"=="0" if exist "%~dp0paper-trader\runtime\python.exe" if exist "%~dp0paper-trader\tools\extract_zip.py" (
  "%~dp0paper-trader\runtime\python.exe" "%~dp0paper-trader\tools\extract_zip.py" "!EZIP!" "!ESTAGE!" > "%TEMP%\paper-trader-oneclick-extract.txt" 2>&1
  if not errorlevel 1 set "EXTRACT_OK=1"
)
if "!EXTRACT_OK!"=="0" if exist "%~dp0runtime\python.exe" if exist "%~dp0tools\extract_zip.py" (
  "%~dp0runtime\python.exe" "%~dp0tools\extract_zip.py" "!EZIP!" "!ESTAGE!" > "%TEMP%\paper-trader-oneclick-extract.txt" 2>&1
  if not errorlevel 1 set "EXTRACT_OK=1"
)
if "!EXTRACT_OK!"=="0" (
  where python >nul 2>&1
  if not errorlevel 1 (
    python -c "import zipfile,sys; z=zipfile.ZipFile(sys.argv[1]); z.extractall(sys.argv[2]); print('files', len(z.namelist())); print('ok')" "!EZIP!" "!ESTAGE!" > "%TEMP%\paper-trader-oneclick-extract.txt" 2>&1
    if not errorlevel 1 set "EXTRACT_OK=1"
  )
)
if "!EXTRACT_OK!"=="0" (
  where py >nul 2>&1
  if not errorlevel 1 (
    py -3 -c "import zipfile,sys; z=zipfile.ZipFile(sys.argv[1]); z.extractall(sys.argv[2]); print('files', len(z.namelist())); print('ok')" "!EZIP!" "!ESTAGE!" > "%TEMP%\paper-trader-oneclick-extract.txt" 2>&1
    if not errorlevel 1 set "EXTRACT_OK=1"
  )
)
type "%TEMP%\paper-trader-oneclick-extract.txt" 2>nul
exit /b 0
