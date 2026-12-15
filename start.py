"""Simple Site Rip launcher.

Started by "Start Simple Site Rip.bat". Keeps everything inside this folder,
updates gallery-dl/yt-dlp when online, then serves the web interface on
http://127.0.0.1:<port> and opens it in the browser.
"""
import glob
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__)).replace("\\", "/")
HOST = "127.0.0.1"   # only this PC. Use "0.0.0.0" to allow other devices on your network (no password protection!)
PORT = 8088          # change it in config\port.txt (or SSR_PORT) - e.g. to run a second copy at the same time
UPDATE_TOOLS_ON_START = True

try:
    PORT = int(os.environ.get("SSR_PORT") or open(f"{ROOT}/config/port.txt").read().strip())
except (OSError, ValueError):
    pass


def log(msg):
    print(time.strftime("%H:%M:%S"), "|", msg, flush=True)


# ---- Everything stays inside this folder ------------------------------------
os.environ.update({
    "SSR_ROOT": ROOT,
    "CONFIG_DIR": f"{ROOT}/config",
    "TASKS_DIR": f"{ROOT}/tasks",
    "DOWNLOADS_DIR": f"{ROOT}/downloads",
    "APPDATA": f"{ROOT}/cache/appdata",            # gallery-dl / yt-dlp caches
    "LOCALAPPDATA": f"{ROOT}/cache/localappdata",
    "PIP_CACHE_DIR": f"{ROOT}/cache/pip",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "PYTHONNOUSERSITE": "1",
    "PYTHONUTF8": "1",
    "PYTHONIOENCODING": "utf-8",
})
for d in ("config", "config/extractors", "tasks", "downloads", "cache/appdata", "cache/localappdata", "cache/pip"):
    os.makedirs(f"{ROOT}/{d}", exist_ok=True)
os.environ["PATH"] = os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "")])

URL = f"http://127.0.0.1:{PORT}/"


def port_in_use():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


if port_in_use():
    log(f"Already running - opening {URL}")
    webbrowser.open(URL)
    sys.exit(0)

# ---- First start: a minimal gallery-dl config (works offline) ----------------
CONFIG = f"{ROOT}/config/gallery-dl.conf"
if not os.path.exists(CONFIG):
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump({
            "extractor": {
                "module-sources": [f"{ROOT}/config/extractors", None],
                "archive-mode": "memory",
                "base-directory": "./gallery-dl/",
            },
            "output": {"mode": "auto", "progress": True},
        }, f, indent=4)
    log("Created config/gallery-dl.conf")


# ---- Portable: follow the folder to wherever it is now -----------------------
def make_portable():
    """Task paths are stored as %APPDIR%; the config points at this copy's site modules."""
    last_file = f"{ROOT}/config/last_root.txt"
    try:
        last = open(last_file, encoding="utf-8").read().strip()
    except OSError:
        last = ""
    for cmd_file in glob.glob(f"{ROOT}/tasks/*/command.txt"):
        try:
            s = open(cmd_file, encoding="utf-8").read()
        except OSError:
            continue
        new = s
        for r in {ROOT, last} - {""}:
            for form in (r, r.replace("/", "\\")):
                new = re.sub(re.escape(form) + r"(?=[/\\'\" ]|$)", "%APPDIR%", new, flags=re.I)
        if new != s:
            with open(cmd_file, "w", encoding="utf-8") as f:
                f.write(new)
    try:
        s = open(CONFIG, encoding="utf-8").read()
        new = re.sub(r'("module-sources"\s*:\s*\[\s*")[^"]*(")', lambda m: m.group(1) + f"{ROOT}/config/extractors" + m.group(2), s)
        if new != s:
            with open(CONFIG, "w", encoding="utf-8") as f:
                f.write(new)
    except OSError:
        pass
    with open(last_file, "w", encoding="utf-8") as f:
        f.write(ROOT)


make_portable()


# ---- Keep gallery-dl / yt-dlp current (skipped when offline) ------------------
def online(host="pypi.org"):
    try:
        with socket.create_connection((host, 443), timeout=3):
            return True
    except OSError:
        return False


if UPDATE_TOOLS_ON_START:
    if online():
        log("Checking for gallery-dl / yt-dlp updates...")
        # yt-dlp-ejs (YouTube's challenge solver) must move with yt-dlp: a newer yt-dlp rejects an older solver
        # and most YouTube formats go missing. (Same rule as the Update button in routes_config.api_tools_update.)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--upgrade", "--no-warn-script-location",
                        "--timeout", "15", "gallery-dl", "yt-dlp", "yt-dlp-ejs"], timeout=180)
    else:
        log("Offline - using the installed gallery-dl / yt-dlp.")

# ---- Serve the interface ------------------------------------------------------
sys.path.insert(0, f"{ROOT}/app")
os.chdir(f"{ROOT}/app")
log("Starting Simple Site Rip...")
from app import app  # noqa: E402
from waitress import serve  # noqa: E402


def open_browser():
    if os.environ.get("SSR_NO_BROWSER") == "1":
        return
    for _ in range(60):
        if port_in_use():
            webbrowser.open(URL)
            return
        time.sleep(0.5)


threading.Thread(target=open_browser, daemon=True).start()
log(f"Simple Site Rip is running at {URL}  -  close this window to stop it.")
serve(app, host=HOST, port=PORT, threads=16, channel_timeout=120, ident="SimpleSiteRip")
