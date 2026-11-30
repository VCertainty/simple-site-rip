# Simple Site Rip - one-time setup (run automatically by "Start Simple Site Rip.bat").
# Downloads a portable Python (python-build-standalone) into .\python, checks it, and
# installs the Python packages from requirements.txt into it. Nothing outside this folder changes.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
$url = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
$sha256 = '96694b50dcfde13d56e40346ddaa552a9cd650290e9b933cecf83c1d82226960'
$tmp = Join-Path $root 'cache\python.tar.gz'

try {
    New-Item -ItemType Directory -Force (Join-Path $root 'cache') | Out-Null
    Write-Host ' [1/3] Downloading portable Python 3.12 (22 MB)...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tmp
    if ((Get-FileHash $tmp -Algorithm SHA256).Hash.ToLower() -ne $sha256) { throw 'The download is damaged or was changed (checksum mismatch). Try again.' }

    Write-Host ' [2/3] Unpacking...'
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'   # Windows' own tar (not one from Git etc.)
    if (-not (Test-Path $tar)) { throw 'Windows tar.exe not found (needs Windows 10 version 1803 or newer).' }
    & $tar -xzf $tmp -C $root
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $root 'python\python.exe'))) { throw 'Could not unpack Python (needs Windows 10 or newer).' }
    Remove-Item $tmp -Force

    Write-Host ' [3/3] Installing gallery-dl, yt-dlp and the web interface packages...'
    $py = Join-Path $root 'python\python.exe'
    & $py -m pip install --disable-pip-version-check --no-warn-script-location -q -r (Join-Path $root 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Installing the packages failed (see above).' }
    Write-Host ' Setup complete.'
    exit 0
}
catch {
    Write-Host (' ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    if (Test-Path (Join-Path $root 'python')) { Remove-Item -Recurse -Force (Join-Path $root 'python') -ErrorAction SilentlyContinue }
    exit 1
}
