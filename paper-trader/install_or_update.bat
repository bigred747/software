@echo off
setlocal
cd /d "%~dp0"
echo Paper Trader install_or_update — vault protected — Live LOCKED
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_or_update.ps1" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" (
  echo INSTALL reported errors. Vault was still protected. Live locked.
  pause
  exit /b %ERR%
)
echo Done. Run Launch_Bot.bat next.
pause
