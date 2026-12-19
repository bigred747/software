@echo off
setlocal
cd /d "%~dp0"
echo Paper Trader Command Center — Live LOCKED — paper only
echo.
where python >nul 2>&1
if errorlevel 1 (
  echo Python not found on PATH. Install Python 3.11+ then retry.
  pause
  exit /b 1
)
python -c "import fastapi,uvicorn" 1>nul 2>nul
if errorlevel 1 (
  echo Installing Command Center deps...
  python -m pip install -r "%~dp0requirements-command-center.txt"
)
if not "%PAPER_CC_PIN%"=="" goto run
if exist "%~dp0command_center_pin.json" goto run
set PAPER_CC_PIN=246810
echo First-run PIN defaulted to 246810 — change with set PAPER_CC_PIN=...
:run
python -m paper_trader.command_center %*
echo.
pause
