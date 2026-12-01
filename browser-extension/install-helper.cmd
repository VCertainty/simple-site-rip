@echo off
rem Shared helper for the "SSR - Add right-click to <browser>.bat" files next to it.
rem Opens the browser on its Extensions page, copies this folder's path to the clipboard and shows the
rem 3 clicks left to do. Browsers don't let a script add an extension by itself (an anti-malware rule),
rem so the user still turns on Developer mode and presses "Load unpacked" once.
rem Arguments: %1 browser name, %2 its extensions page, %3..%5 places its program may be installed.
setlocal
set "NAME=%~1"
set "PAGE=%~2"
set "EXE="
for %%P in ("%~3" "%~4" "%~5") do if not defined EXE if exist "%%~P" set "EXE=%%~P"
if not defined EXE (
  echo %NAME% was not found on this PC.
  echo If it is installed somewhere unusual, open %PAGE% in it yourself and follow the README.
  pause
  exit /b 1
)

rem This folder, without the trailing backslash (the folder picker wants it that way).
set "EXT=%~dp0"
set "EXT=%EXT:~0,-1%"
rem "set /p" with no input prints the text without a line break, so the clipboard holds just the path.
rem If the clipboard can't be used (rare), the steps say to type the path shown below instead.
set "HOW=press Ctrl+V (the path is already copied for you)"
(<nul set /p "=%EXT%" | clip) 2>nul || set "HOW=type the Folder path shown below"

start "" "%EXE%" "%PAGE%"

echo.
echo  Adding "Send to SSR" to the right-click menu in %NAME%
echo  ---------------------------------------------------------
echo  %NAME% is now open on its Extensions page. Three clicks left:
echo.
echo   1. Turn on "Developer mode" (a switch on that page).
echo   2. Press "Load unpacked".
echo   3. In the folder window, click the address bar at the top, %HOW%,
echo      press Enter, then press "Select Folder".
echo.
echo  Done: right-click any link to see "Send link to SSR Quick Download".
echo  Keep this folder where it is - %NAME% loads the extension from it.
echo.
echo  Folder: %EXT%
echo.
pause
