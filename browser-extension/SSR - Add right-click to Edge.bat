@echo off
rem Opens Edge on its Extensions page and shows the 3 clicks that add "Send to SSR" to the right-click menu.
call "%~dp0install-helper.cmd" "Microsoft Edge" "edge://extensions" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" "%LocalAppData%\Microsoft\Edge\Application\msedge.exe"
