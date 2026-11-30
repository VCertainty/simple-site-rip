# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Web routes for logins: importing cookies from a browser, and OAuth sign-in through gallery-dl.
"""
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import urllib.request

from flask import jsonify, redirect, request, url_for

from .common import (
    CONFIG_FILE, CONFIG_ROOT, CREATE_NO_WINDOW, OAUTH_SITES, OAUTH_STDIN_SITES, TASKS_ROOT, _ANSI_RE,
    _cache_has_token, _oauth_cache_path, is_valid_slug, read_text, write_text)
from .logparse import _split_cmd
from .engine import _invalidate_task_cache, load_tasks
from .web import app
from .routes_tasks import _task_dir_or_404


# ── Import cookies straight from a browser (Config > OAuth) ──────────────────
_BROWSERS = [
    ("opera", "Opera", "%APPDATA%\\Opera Software\\Opera Stable", "chromium"),
    ("operagx", "Opera GX", "%APPDATA%\\Opera Software\\Opera GX Stable", "chromium"),
    ("chrome", "Chrome", "%LOCALAPPDATA%\\Google\\Chrome\\User Data", "chromium"),
    ("edge", "Edge", "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data", "chromium"),
    ("brave", "Brave", "%LOCALAPPDATA%\\BraveSoftware\\Brave-Browser\\User Data", "chromium"),
    ("firefox", "Firefox", "%APPDATA%\\Mozilla\\Firefox\\Profiles", "firefox"),
]

_COOKIE_EXPORT_SCRIPT = r'''
import json, logging, sys, http.cookiejar
from gallery_dl import cookies
warn = []
class H(logging.Handler):
    def emit(self, r): warn.append(r.getMessage()[:200])
logging.getLogger().addHandler(H()); logging.getLogger().setLevel(logging.WARNING)
browser, profile, domain, out = sys.argv[1], sys.argv[2] or None, sys.argv[3], sys.argv[4]
jar = cookies.load_cookies((browser, profile, None, None, domain))
moz = http.cookiejar.MozillaCookieJar(out)
n = empty = 0
exp = []
names = set()
for c in jar:
    if not c.value:
        empty += 1
        continue
    moz.set_cookie(c); n += 1; names.add(c.name)
    if c.expires: exp.append(c.expires)
moz.save(ignore_discard=True, ignore_expires=True)
print(json.dumps({"count": n, "unreadable": empty, "names": sorted(names)[:30],
                  "first_expiry": min(exp) if exp else None, "warnings": warn[:5]}))
'''


def _real_user_dirs() -> dict:
    """The user's real AppData folders (the app points APPDATA/LOCALAPPDATA at its own cache)."""
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return {"APPDATA": os.path.join(home, "AppData", "Roaming"),
            "LOCALAPPDATA": os.path.join(home, "AppData", "Local")}


def _expand_real(path: str) -> str:
    """Replace %APPDATA% / %LOCALAPPDATA% with the user's real folders (see _real_user_dirs)."""
    for k, v in _real_user_dirs().items():
        path = path.replace(f"%{k}%", v)
    return path


def _browser_profiles(kind: str, root: str) -> list:
    """Profiles of one browser that have a cookie file: Firefox profile folders, or Chromium's
    'Default' and 'Profile N'.
    """
    out = []
    if kind == "firefox":
        for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            if os.path.exists(os.path.join(root, d, "cookies.sqlite")):
                out.append({"id": os.path.join(root, d), "name": d, "file": os.path.join(root, d, "cookies.sqlite")})
        return out
    for d in ["Default"] + sorted(x for x in (os.listdir(root) if os.path.isdir(root) else []) if x.startswith("Profile ")):
        for f in (os.path.join(root, d, "Network", "Cookies"), os.path.join(root, d, "Cookies")):
            if os.path.exists(f):
                out.append({"id": d, "name": d, "file": f})
                break
    return out


def _file_locked(path: str) -> bool:
    """True when Windows won't let us read the file (usually: the browser is open and holds it)."""
    try:
        with open(path, "rb") as f:
            f.read(1)
        return False
    except PermissionError:
        return True
    except OSError:
        return False


@app.route("/api/browser-cookies/scan")
def api_browser_cookies_scan():
    """Find the installed browsers and their profiles for 'Import cookies from your browser',
    including whether each can be read right now.
    """
    res = []
    for key, label, root, kind in _BROWSERS:
        root = _expand_real(root)
        if not os.path.isdir(root):
            continue
        app_bound = False
        if kind == "chromium":
            try:
                with open(os.path.join(root, "Local State"), encoding="utf-8") as f:
                    app_bound = "app_bound_encrypted_key" in (json.load(f).get("os_crypt") or {})
            except (OSError, ValueError):
                pass
        profiles = _browser_profiles(kind, root)
        for p in profiles:
            p["locked"] = _file_locked(p.pop("file"))
        locked = any(p["locked"] for p in profiles)
        if not profiles:
            state, note = "none", "No cookie store found."
        elif locked:
            state, note = "locked", f"{label} is open and locks its cookie file. Close {label} completely (also from the system tray), then press Import."
        elif app_bound:
            state, note = "partial", (f"{label} encrypts new cookies so only {label} itself can read them. Older cookies may import; "
                                      "if a site still fails, use the 'Get cookies.txt LOCALLY' extension and attach the file to the task.")
        else:
            state, note = "ready", "Ready to import."
        res.append({"browser": "opera" if key == "operagx" else key, "key": key, "label": label, "root": root,
                    "profiles": profiles, "state": state, "note": note, "app_bound": app_bound})
    return jsonify({"browsers": res})


@app.route("/api/browser-cookies/import", methods=["POST"])
def api_browser_cookies_import():
    """Import one site's cookies from a browser profile into cookies.txt of the chosen tasks."""
    d = request.get_json(silent=True) or {}
    key = d.get("browser", "")
    entry = next((b for b in _BROWSERS if b[0] == key), None)
    domain = (d.get("domain") or "").strip().lower()
    domain = re.sub(r"^https?://", "", domain).split("/")[0].removeprefix("www.")
    slugs = [s for s in d.get("slugs") or [] if is_valid_slug(s) and os.path.isdir(os.path.join(TASKS_ROOT, s))]
    if not entry or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain or "-"):
        return jsonify({"error": "Pick a browser and enter a site like example.com"}), 400
    if not slugs:
        return jsonify({"error": "Pick at least one task to receive the cookies."}), 400
    profile = d.get("profile") or ""
    if entry[0] == "operagx":
        profile = os.path.join(_expand_real(entry[2]), profile or "Default")
    browser = "opera" if entry[0] == "operagx" else entry[0]
    if entry[0] == "opera":
        profile = ""   # Opera has a single profile; gallery-dl finds it itself
    tmp = os.path.join(CONFIG_ROOT, f"cookies-import-{secrets.token_hex(4)}.txt")
    try:
        env = os.environ.copy()
        env.update(_real_user_dirs())   # so gallery-dl finds the browser's real profile folders
        p = subprocess.run([sys.executable, "-c", _COOKIE_EXPORT_SCRIPT, browser, profile, domain, tmp],
                           capture_output=True, text=True, timeout=90, env=env, creationflags=0x08000000 if os.name == "nt" else 0)
        if p.returncode != 0:
            err = (p.stderr or p.stdout).strip().splitlines()[-1:] or ["unknown error"]
            msg = err[0]
            if "Permission denied" in msg or "being used" in msg:
                msg = f"{entry[1]} is still open and locks its cookie file. Close it completely and try again."
            return jsonify({"error": msg}), 500
        info = json.loads(p.stdout.strip().splitlines()[-1])
        if not info["count"]:
            extra = " Some cookies could not be decrypted (browser encryption)." if info["unreadable"] else ""
            hint = (" If you are logged in there, the browser may be set to delete cookies when it closes "
                    "(Opera: Settings > Privacy > 'Clear cookies and site data when you quit')."
                    if entry[3] == "chromium" else "")
            return jsonify({"error": f"No usable cookies for {domain} in {entry[1]}. Log in to {domain} in {entry[1]} first.{extra}{hint}",
                            "info": info}), 404
        done = []
        for s in slugs:
            tf = os.path.join(TASKS_ROOT, s)
            dst = os.path.join(tf, "cookies.txt")
            if os.path.exists(dst):
                shutil.copy2(dst, dst + ".bak")
            shutil.copy(tmp, dst)
            cpath = os.path.join(tf, "command.txt")
            cmd = read_text(cpath) or ""
            if cmd and "--cookies" not in cmd:
                parts = _split_cmd(cmd)
                parts[1:1] = ["--cookies", "cookies.txt"]
                write_text(cpath, " ".join(shlex.quote(x) for x in parts))
            done.append(read_text(os.path.join(tf, "name.txt")) or s)
        _invalidate_task_cache()
        info["tasks"] = done
        return jsonify({"ok": True, "info": info})
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Reading the browser's cookies took too long."}), 500
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ── OAuth sign-in (gallery-dl oauth:<site>) ─────────────────────────────────────
_oauth = {"proc": None, "site": "", "slug": "", "log": os.path.join(CONFIG_ROOT, "oauth.log")}


def _oauth_running() -> bool:
    """True while a gallery-dl OAuth sign-in is in progress."""
    return _oauth["proc"] is not None and _oauth["proc"].poll() is None


def _client_id_set(site: str) -> bool:
    """True when the user put their own client-id / api-key for this site in gallery-dl.conf."""
    try:
        ext = (json.loads(read_text(CONFIG_FILE) or "{}").get("extractor") or {}).get(site) or {}
        return bool(ext.get("client-id") or ext.get("api-key"))
    except ValueError:
        return False


def _oauth_context() -> dict:
    """Template values for the OAuth tab: tasks using OAuth, the sites, and the sign-in in progress."""
    tasks_list = load_tasks()
    return {"oauth_tasks": [t for t in tasks_list if t.get("oauth_site")], "oauth_sites": OAUTH_SITES,
            "oauth_stdin_sites": OAUTH_STDIN_SITES, "client_ids": {s: _client_id_set(s) for s in OAUTH_SITES},
            "active_task": _oauth["slug"] if _oauth_running() else ""}


@app.route("/oauth")
def oauth_page():
    """Old address: the OAuth page is now a tab on the Config page."""
    return redirect(url_for("config_page") + "#tabOAuth")


@app.route("/api/oauth/start", methods=["POST"])
def api_oauth_start():
    """Start 'gallery-dl oauth:<site>' for a task's site; its output goes to config/oauth.log."""
    slug = (request.get_json(silent=True) or request.form or {}).get("slug", "")
    tf = _task_dir_or_404(slug)
    site = read_text(os.path.join(tf, "oauth_site.txt")).strip() if tf else ""
    if site not in OAUTH_SITES:
        return jsonify({"error": "This task has no OAuth site set."}), 400
    if _oauth_running():
        return jsonify({"error": "A sign-in is already in progress - stop it first."}), 409
    os.makedirs(os.path.dirname(_oauth_cache_path(site)), exist_ok=True)
    logf = open(_oauth["log"], "w", encoding="utf-8")
    cmd = [sys.executable, "-m", "gallery_dl", "--config", CONFIG_FILE, "--cache-file", _oauth_cache_path(site), f"oauth:{site}"]
    _oauth.update(site=site, slug=slug, proc=subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=logf, stderr=subprocess.STDOUT, text=True, cwd=CONFIG_ROOT,
        env=dict(os.environ, PYTHONUNBUFFERED="1"), creationflags=CREATE_NO_WINDOW))
    return jsonify({"ok": True})


@app.route("/api/oauth/log")
def api_oauth_log():
    """Progress of the OAuth sign-in: its log and whether a login is saved yet."""
    site = _oauth["site"]
    return jsonify({"running": _oauth_running(), "site": site, "slug": _oauth["slug"],
                    "log": _ANSI_RE.sub("", read_text(_oauth["log"]))[-20000:],
                    "authenticated": bool(site) and _cache_has_token(_oauth_cache_path(site))})


@app.route("/api/oauth/paste", methods=["POST"])
def api_oauth_paste():
    """Hand the pasted redirect address (or code) to the waiting gallery-dl sign-in."""
    raw = ((request.get_json(silent=True) or request.form or {}).get("value") or "").strip()
    if not _oauth_running():
        return jsonify({"error": "Start the sign-in first."}), 409
    if not raw:
        return jsonify({"error": "Paste the address (or code) first."}), 400
    if _oauth["site"] in OAUTH_STDIN_SITES:
        code = raw.rsplit("=", 1)[-1].split("&")[0]
        _oauth["proc"].stdin.write(code + "\n")
        _oauth["proc"].stdin.flush()
        return jsonify({"ok": True})
    query = urllib.parse.urlsplit(raw).query if "://" in raw else raw.lstrip("?")
    if "code=" not in query and "oauth_verifier=" not in query and "token=" not in query:
        return jsonify({"error": "That doesn't look like the redirect address (it should contain code=...)."}), 400
    try:
        urllib.request.urlopen(f"http://localhost:6414/?{query}", timeout=10).read()
    except urllib.error.HTTPError:
        pass
    except Exception as exc:
        return jsonify({"error": f"Could not hand the code to gallery-dl ({exc})."}), 502
    return jsonify({"ok": True})


@app.route("/api/oauth/stop", methods=["POST"])
def api_oauth_stop():
    """Cancel the OAuth sign-in in progress."""
    if _oauth_running():
        _oauth["proc"].terminate()
    return jsonify({"ok": True})


@app.route("/api/oauth/reset", methods=["POST"])
def api_oauth_reset():
    """Forget the saved OAuth login for a site (deletes its cache file)."""
    site = ((request.get_json(silent=True) or request.form or {}).get("site") or "")
    if site not in OAUTH_SITES:
        return jsonify({"error": "Unknown site"}), 400
    try:
        os.remove(_oauth_cache_path(site))
    except OSError:
        pass
    _invalidate_task_cache()
    return jsonify({"ok": True})
