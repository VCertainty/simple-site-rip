# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""The optional Kavita comic reader: one-click install into the app folder, start/stop, API calls.
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import urllib.request

from .common import APP_NAME, APP_ROOT, _expand_root, _to_portable, log, read_text, write_text
from .messages import _add_message
from .library import LIBRARY_FILE, _library_rescan, _library_settings


# ── Kavita (optional comic reader): one-click install inside this folder ────
# Kavita (https://github.com/Kareadita/Kavita, GPL-3.0) is NOT part of this download. "Install Kavita"
# fetches its official Windows release, checks the checksum GitHub publishes, and unpacks it unmodified.
KAVITA_DIR = os.path.join(APP_ROOT, "kavita")
KAVITA_EXE = os.path.join(KAVITA_DIR, "Kavita", "Kavita.exe")
KAVITA_LIBRARY = os.path.join(APP_ROOT, "library")          # Kavita's library folder (holds the comics folder)
KAVITA_RELEASE_API = "https://api.github.com/repos/Kareadita/Kavita/releases/latest"
_KAVITA_JOB = {"running": False, "step": "", "error": "", "done": False}


def _port_free(port: int) -> bool:
    """True when nothing is listening on this port on 127.0.0.1."""
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _kavita_port() -> int:
    """The port Kavita uses, from its settings files (5000 when not set yet)."""
    for name in ("appsettings.json", "appsettings-init.json"):   # appsettings.json only exists after the first start
        text = read_text(os.path.join(KAVITA_DIR, "Kavita", "config", name)).lstrip("\ufeff")
        try:
            port = int(json.loads(text).get("Port") or 0) if text.strip() else 0
        except (ValueError, AttributeError):
            port = 0
        if port:
            return port
    return 5000


def _port_pid(port: int) -> str:
    """Process ID listening on a port, from netstat ('' when none). Windows only."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, creationflags=0x08000000).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3] == "LISTENING":
            return parts[4]
    return ""


def _pid_is_our_kavita(pid: str) -> bool:
    """True only when the process is this folder's Kavita.exe (never another Kavita on the PC)."""
    if not pid or os.name != "nt":
        return False
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"(Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue).Path"],
                         capture_output=True, text=True, creationflags=0x08000000).stdout.strip()
    return bool(out) and os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(KAVITA_EXE))


def _kavita_running() -> bool:
    """True when Kavita is installed here and something answers on its port."""
    return os.path.exists(KAVITA_EXE) and not _port_free(_kavita_port())


def _kavita_state() -> dict:
    """Kavita status for the Library tab: installed, version, port, address, running, install progress."""
    installed = os.path.exists(KAVITA_EXE)
    port = _kavita_port() if installed else 0
    return {"installed": installed, "version": read_text(os.path.join(KAVITA_DIR, "version.txt")).strip(),
            "port": port, "url": f"http://127.0.0.1:{port}" if port else "", "running": installed and _kavita_running(),
            "job": dict(_KAVITA_JOB)}


def _kavita_start() -> bool:
    """Start this folder's Kavita (detached, no window) and wait up to 90 s for it to answer.
    Raises RuntimeError when another program already uses the port.
    """
    if not os.path.exists(KAVITA_EXE):
        return False
    if _kavita_running():
        if _pid_is_our_kavita(_port_pid(_kavita_port())):
            return True
        raise RuntimeError(f"Port {_kavita_port()} is used by another program (another Kavita?). Stop it, or change "
                           f"'Port' in kavita/Kavita/config/appsettings.json.")
    flags = (0x00000008 | 0x00000200 | 0x08000000) if os.name == "nt" else 0   # detached, new group, no window
    subprocess.Popen([KAVITA_EXE], cwd=os.path.dirname(KAVITA_EXE), creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(90):
        if _kavita_running():
            return True
        time.sleep(1)
    return False


def _kavita_stop() -> None:
    """End the Kavita that this folder started (found by its port, checked by its program name)."""
    if os.name != "nt" or not os.path.exists(KAVITA_EXE):
        return
    pid = _port_pid(_kavita_port())
    if _pid_is_our_kavita(pid):
        subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, creationflags=0x08000000)


def _kavita_api(path: str, body=None, token: str = "", method: str = "POST") -> dict:
    """Call Kavita's web API on this PC and return the JSON answer ({} when empty).
    Raises RuntimeError with Kavita's message on an HTTP error.
    """
    url = f"http://127.0.0.1:{_kavita_port()}{path}"
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    headers = {"Content-Type": "application/json", "User-Agent": APP_NAME}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Kavita said {exc.code}: {detail}") from None
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}


def _ensure_comics_link(comics: str) -> str:
    """Kavita needs sub-folders inside its library folder. A comics folder elsewhere is linked in (a junction)."""
    comics = os.path.abspath(_expand_root(comics))
    os.makedirs(comics, exist_ok=True)
    os.makedirs(KAVITA_LIBRARY, exist_ok=True)
    lib = os.path.abspath(KAVITA_LIBRARY)
    if os.path.dirname(comics).lower() == lib.lower():
        return comics
    link = os.path.join(lib, os.path.basename(comics.rstrip("\\/")) or "Comics")
    if os.path.lexists(link) and os.path.realpath(link).lower() != comics.lower():
        subprocess.run(["cmd", "/c", "rmdir", link], capture_output=True, creationflags=0x08000000)
    if not os.path.lexists(link):
        subprocess.run(["cmd", "/c", "mklink", "/J", link, comics], capture_output=True, creationflags=0x08000000)
    return comics


def _kavita_install(username: str, password: str, comics: str) -> None:
    """Background job for 'Install Kavita': download the official Windows release, check its checksum,
    unpack it (an update keeps the existing config), set it to this PC only on a free port, start it,
    and on the first install create the account and the 'Comics' library. Progress is in _KAVITA_JOB.
    """
    job = _KAVITA_JOB
    job.update(running=True, step="Finding the latest Kavita release…", error="", done=False)
    try:
        req = urllib.request.Request(KAVITA_RELEASE_API, headers={"User-Agent": APP_NAME, "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            rel = json.load(r)
        asset = next(a for a in rel.get("assets", []) if a.get("name") == "kavita-win-x64.tar.gz")
        digest = (asset.get("digest") or "").split(":", 1)[-1].lower()
        version = rel.get("tag_name", "")
        tmp = os.path.join(APP_ROOT, "cache", "kavita-win-x64.tar.gz")
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        job["step"] = f"Downloading Kavita {version} ({asset['size'] / 1e6:.0f} MB)…"
        h = hashlib.sha256()
        with urllib.request.urlopen(urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": APP_NAME}),
                                    timeout=60) as r, open(tmp, "wb") as f:
            got = 0
            for chunk in iter(lambda: r.read(1 << 20), b""):
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                job["step"] = f"Downloading Kavita {version}… {got / 1e6:.0f} of {asset['size'] / 1e6:.0f} MB"
        if not digest or h.hexdigest() != digest:
            raise RuntimeError("The download's checksum doesn't match the one GitHub publishes - not installed.")

        job["step"] = "Unpacking…"
        _kavita_stop()
        staging = KAVITA_DIR + ".new"
        shutil.rmtree(staging, ignore_errors=True)
        with tarfile.open(tmp) as t:
            t.extractall(staging, filter="data")
        old_config = os.path.join(KAVITA_DIR, "Kavita", "config")
        if os.path.isdir(old_config):   # an update keeps the existing account, library and settings
            shutil.rmtree(os.path.join(staging, "Kavita", "config"), ignore_errors=True)
            shutil.move(old_config, os.path.join(staging, "Kavita", "config"))
        shutil.rmtree(KAVITA_DIR, ignore_errors=True)
        os.replace(staging, KAVITA_DIR)
        write_text(os.path.join(KAVITA_DIR, "version.txt"), version)
        os.remove(tmp)
        first_run = not os.path.exists(os.path.join(KAVITA_DIR, "Kavita", "config", "appsettings.json"))
        if first_run:   # this PC only, on a free port
            init = os.path.join(KAVITA_DIR, "Kavita", "config", "appsettings-init.json")
            cfg = json.loads(read_text(init).lstrip("\ufeff") or "{}")
            cfg["Port"] = next(p for p in range(5000, 5100) if _port_free(p))
            cfg["IpAddresses"] = "127.0.0.1"
            write_text(init, json.dumps(cfg, indent=2))

        job["step"] = "Starting Kavita…"
        comics = _ensure_comics_link(comics)
        if not _kavita_start():
            raise RuntimeError("Kavita didn't start - see the Troubleshooting guide.")
        s = _library_settings()
        if first_run:
            job["step"] = "Creating your Kavita account and library…"
            for _ in range(30):   # Kavita answers HTTP a little before its API is ready
                try:
                    if not _kavita_api("/api/admin/exists", method="GET"):
                        break
                except (RuntimeError, OSError):
                    pass
                time.sleep(2)
            _kavita_api("/api/Account/register", {"username": username, "email": f"{username}@example.com", "password": password})
            me = _kavita_api("/api/Account/login", {"username": username, "password": password})
            _kavita_api("/api/Library/create", {
                "id": 0, "name": "Comics", "type": 0, "folders": [os.path.abspath(KAVITA_LIBRARY)],
                "folderWatching": True, "includeInDashboard": True, "includeInSearch": True, "manageCollections": True,
                "manageReadingLists": True, "allowScrobbling": False, "allowMetadataMatching": False,
                "enableMetadata": True, "removePrefixForSortName": False, "inheritWebLinksFromFirstChapter": False,
                "defaultLanguage": "", "metadataProvider": 3, "fileGroupTypes": [1], "excludePatterns": []},
                token=me.get("token", ""))
            s.update(kavita_key=me.get("apiKey", ""))
        s.update(comicinfo=True, kavita_url=f"http://127.0.0.1:{_kavita_port()}", kavita_autostart=True,
                 comics_folder=_to_portable(comics.replace("\\", "/")))
        write_text(LIBRARY_FILE, json.dumps(s, indent=2))
        _library_rescan()
        job.update(step="Kavita is ready.", done=True)
        _add_message("ok", "Kavita is ready", f"Open it at http://127.0.0.1:{_kavita_port()} and sign in as "
                     f"'{username}'. Finished downloads moved to {comics} appear there.")
    except Exception as exc:
        log.warning("Kavita install failed", exc_info=True)
        job.update(error=str(exc) or exc.__class__.__name__, step="")
        _add_message("error", "Kavita install failed", str(exc))
    finally:
        job["running"] = False


def _kavita_on_startup() -> None:
    """At start-up: re-link the comics folder into Kavita's library and start Kavita if autostart is on."""
    s = _library_settings()
    if os.path.exists(KAVITA_EXE):
        if s.get("comics_folder"):
            try:
                _ensure_comics_link(s["comics_folder"])   # re-link after the folder moved (portable)
            except OSError:
                pass
        if s.get("kavita_autostart"):
            def _auto():
                """Start Kavita in the background; a port clash becomes a message in the bell."""
                try:
                    _kavita_start()
                except RuntimeError as exc:
                    _add_message("warn", "Kavita didn't start", str(exc))
            threading.Thread(target=_auto, daemon=True).start()
