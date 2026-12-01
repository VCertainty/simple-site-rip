@echo off
rem Opens Chrome on its Extensions page and shows the 3 clicks that add "Send to SSR" to the right-click menu.
call "%~dp0install-helper.cmd" "Google Chrome" "chrome://extensions" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" "%LocalAppData%\Google\Chrome\Application\chrome.exe"
