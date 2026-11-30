@echo off
rem Simple Site Rip - double-click to start. Close this window to stop.
setlocal
cd /d "%~dp0"
title Simple Site Rip
if not exist "python\python.exe" (
  echo.
  echo  First start: setting up a private copy of Python and the download tools.
  echo  This needs internet once and takes 1-3 minutes. Nothing is installed on Windows.
  echo.
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\setup.ps1"
  if errorlevel 1 (
    echo.
    echo  Setup did not finish - see the message above. Check your internet connection and try again.
    pause
    exit /b 1
  )
)
"python\python.exe" -s "start.py"
if errorlevel 1 pause
