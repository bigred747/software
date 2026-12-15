@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Paper Trader — open computer desk
cd /d "%~dp0"

set "DESK=%USERPROFILE%\Documents\Paper Trader"
set "HERE=%~dp0"
if "!HERE:~-1!"=="\" set "HERE=!HERE:~0,-1!"

rem Prefer Documents desk only when it has the bundled runtime.
if exist "%DESK%\launch.py" if exist "%DESK%\runtime\python.exe" (
  echo Opening Documents\Paper Trader...
  cd /d "%DESK%"
  call "Start-Paper-Trader.bat"
  exit /b %errorlevel%
)

rem This extract has runtime — open it ^(and install into Documents on serve^).
if exist "%HERE%\runtime\python.exe" if exist "%HERE%\launch.py" (
  echo Opening this folder ^(will install into Documents on first open^)...
  call "%HERE%\Start-Paper-Trader.bat"
  exit /b %errorlevel%
)

echo No bundled runtime here or in Documents\Paper Trader.
echo Start will look for FULL Paper-Trader.zip and unpack it.
call "%HERE%\Start-Paper-Trader.bat"
exit /b %errorlevel%
