@echo off
rem Opens Brave on its Extensions page and shows the 3 clicks that add "Send to SSR" to the right-click menu.
call "%~dp0install-helper.cmd" "Brave" "brave://extensions" "%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe" "%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe" "%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe"
