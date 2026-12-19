@echo off
setlocal
cd /d "%~dp0"
title Paper Trader · Live LOCKED
echo ============================================================
echo  Paper Trader Launch_Bot · Windows 11
echo  Schwab vault: %%LOCALAPPDATA%%\LuxeSchwabBot\vault
echo  Live trading: LOCKED · paper only
echo ============================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  where py >nul 2>&1
  if errorlevel 1 (
    echo Python not found. Install Python 3.11+ and re-run.
    pause
    exit /b 1
  )
  set PY=py -3
) else (
  set PY=python
)

echo [preflight] Backing up Schwab vault ^(never overwritten by zip^)...
%PY% -c "from paper_trader.schwab_vault import preflight_protect; import json; print(json.dumps(preflight_protect(reason='pre-start'), indent=2))"
if errorlevel 1 (
  echo Vault preflight warning — continuing with desk start.
)

echo.
echo [doctor] All-Green pre-flight...
%PY% launch.py doctor
if errorlevel 1 (
  echo Doctor reported FAIL — fix items above, then re-run Launch_Bot.bat
  pause
  exit /b 1
)

echo.
echo Starting desk on 127.0.0.1:8765 ...
%PY% launch.py serve
echo.
pause
