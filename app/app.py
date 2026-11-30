# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
#
# Runs gallery-dl tasks (saved URL lists + options) on demand or on a schedule,
# with live logs, per-gallery progress, run reports and a portable Windows layout.
import datetime as dt
import glob
import hashlib
import io
import json
import logging
import os
import re
import secrets
import shlex
import shutil
import socket
import signal
import sqlite3
import subprocess
import tarfile
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from croniter import croniter
from flask import (Flask, Response, flash, jsonify, redirect, render_template, request,
                   send_file, send_from_directory, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from flask_wtf.csrf import CSRFProtect

APP_NAME = "Simple Site Rip"
APP_VERSION = "1.4.2"
HERE = os.path.dirname(os.path.abspath(__file__))
_BASE = os.path.dirname(HERE)

CONFIG_ROOT = os.environ.get("CONFIG_DIR") or os.path.join(_BASE, "config")
TASKS_ROOT = os.environ.get("TASKS_DIR") or os.path.join(_BASE, "tasks")
DOWNLOADS_ROOT = os.environ.get("DOWNLOADS_DIR") or os.path.join(_BASE, "downloads")
CONFIG_FILE = os.path.join(CONFIG_ROOT, "gallery-dl.conf")
DEFAULT_CONFIG_URL = "https://raw.githubusercontent.com/mikf/gallery-dl/master/docs/gallery-dl.conf"
ARCHIVED_LOGS_DIRNAME = "logs_archive"
KEEP_ARCHIVED_LOGS = 5
RECENT_ITEMS = 24
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("simple-site-rip")


def _secret_key() -> str:
    """The key Flask signs sessions with: read from config/.secret_key, or made once and saved there."""
    path = os.path.join(CONFIG_ROOT, ".secret_key")
    try:
        key = open(path, encoding="utf-8").read().strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    os.makedirs(CONFIG_ROOT, exist_ok=True)
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__, static_folder=os.path.join(HERE, "static"), template_folder=os.path.join(HERE, "templates"))
app.config.update(SECRET_KEY=_secret_key(), MAX_CONTENT_LENGTH=64 * 1024 * 1024, SEND_FILE_MAX_AGE_DEFAULT=0,
                  WTF_CSRF_TIME_LIMIT=None)
csrf = CSRFProtect(app)


@app.context_processor
def _globals():
    """Values every page template can use: app name and version, the comics folder, and the custom-look CSS."""
    return {"app_name": APP_NAME, "app_version": APP_VERSION,
            "comics_folder": _library_settings().get("comics_folder", "") if request.endpoint == "tasks" else "",
            "ui_css": _ui_css(_ui_settings())}


# ── Optional password (Config > Security) ────────────────────────────────────
PASSWORD_FILE = os.path.join(CONFIG_ROOT, "password.txt")
app.permanent_session_lifetime = dt.timedelta(days=30)
_OPEN_ENDPOINTS = {"login", "static", "healthz"}


def _password_hash() -> str:
    """The saved password hash from config/password.txt ('' when no password is set)."""
    return read_text(PASSWORD_FILE).strip()


@app.before_request
def _require_password():
    """Runs before every request: when a password is set, send signed-out visitors to the sign-in page
    (API calls get a 401 instead). Static files, /login and /healthz stay open.
    """
    if request.endpoint in _OPEN_ENDPOINTS or not _password_hash() or session.get("signed_in"):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "Sign in first."}), 401
    return redirect(url_for("login", next=request.full_path if request.query_string else request.path))


@app.route("/login", methods=["GET", "POST"])
def login():
    """Sign-in page. Only redirects to addresses inside this app, and waits a moment after a wrong password."""
    nxt = request.form.get("next") or request.args.get("next", "")
    if not nxt.startswith("/") or nxt.startswith("//"):
        nxt = url_for("tasks")
    if not _password_hash():
        return redirect(nxt)
    error = ""
    if request.method == "POST":
        if check_password_hash(_password_hash(), request.form.get("password", "")):
            session.clear()
            session.permanent = True
            session["signed_in"] = True
            return redirect(nxt)
        time.sleep(1.5)   # slows down guessing
        error = "Wrong password."
    return render_template("login.html", next=nxt, error=error)


# ── Personal look (Config > UI) ──────────────────────────────────────────────
UI_FILE = os.path.join(CONFIG_ROOT, "ui.json")
UI_FONTS = ["Aptos", "Segoe UI", "Arial", "Verdana", "Tahoma", "Trebuchet MS", "Calibri", "Georgia",
            "Times New Roman", "Consolas", "Comic Sans MS"]
UI_COLOURS = {   # key: (label, help)
    "text": ("Text", "Normal text everywhere"),
    "muted": ("Secondary text", "Hints, labels and grey notes"),
    "heading": ("Headings", "Page and card titles"),
    "accent": ("Accent", "Highlights, selected tabs, focus outlines"),
    "link": ("Links", "Clickable text links"),
    "btn_text": ("Button text", "Text on buttons and top-bar tiles"),
    "tip_text": ("Tooltip text", "Text in the hover tips"),
    "tip_bg": ("Tooltip background", "Background of the hover tips"),
    "bg": ("Page background", "Behind everything"),
    "panel": ("Panel background", "Cards, side bar and top bar"),
}
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
UI_ROLES = {   # part of the page: (label, CSS selectors)
    "titles": ("Titles", "h1, h2, h3, h4, .card-title, .t-det-name, .navbar-brand, .t-group-label, .t-sidebar-hd > span:first-child, "
                         ".today-table th, .t-disk-label > span:first-child, .modal-title, .ck-title, .form-label, .today-tile"),
    "buttons": ("Tabs & buttons", ".btn, .t-btn, .t-hd-btn, #btnNew, .nav-link, .t-tab, .t-filter-chip, .m-tab, .bell-tab, "
                                  ".bell-hd-btn, .warn-bar-btn, .bell-arch, .m-back, .hx-toggle, button:not(.t-item)"),
    "tooltips": ("Tooltips", ".tooltip, .tooltip-inner, .hx-tip"),
    "body": ("Body text", "body, input, select, textarea"),
}
UI_WEIGHTS = {100: "Thin", 200: "Extra Light", 300: "Light", 400: "Regular", 500: "Medium", 600: "Semi Bold",
              700: "Bold", 800: "Extra Bold", 900: "Black"}


def _ui_settings() -> dict:
    """The saved look from config/ui.json ({} when unset or unreadable)."""
    try:
        s = json.loads(read_text(UI_FILE) or "{}")
        return s if isinstance(s, dict) else {}
    except ValueError:
        return {}


UI_FITS = {   # value: (label, CSS background position / size / repeat)
    "fill": ("Fill", "center / cover no-repeat"),
    "fit": ("Fit", "center / contain no-repeat"),
    "stretch": ("Stretch", "center / 100% 100% no-repeat"),
    "tile": ("Tile", "left top / auto repeat"),
    "center": ("Centre", "center / auto no-repeat"),
}
_UI_PICS = {"page": "ui-background", "panel": "ui-panel"}


def _ui_picture(which: str = "page") -> str:
    """Path of the uploaded page ('page') or panel ('panel') picture, or '' when there is none."""
    for ext in ("jpg", "png", "webp", "gif"):
        p = os.path.join(CONFIG_ROOT, f"{_UI_PICS[which]}.{ext}")
        if os.path.exists(p):
            return p
    return ""


def _ui_background_file() -> str:
    """Path of the page background picture, or ''."""
    return _ui_picture("page")


def _ui_clean(form) -> dict:
    """Only known keys with safe values (they end up inside a <style> block)."""
    s = {}
    font = form.get("font", "")
    if font in UI_FONTS:
        s["font"] = font
    elif font == "custom" and re.fullmatch(r"[A-Za-z0-9 ._-]{1,40}", form.get("font_custom", "").strip()):
        s["font"] = form.get("font_custom", "").strip()
    try:
        scale = int(form.get("scale") or 100)
        if scale != 100:
            s["scale"] = max(80, min(140, scale))
    except ValueError:
        pass
    for k in UI_COLOURS:
        v = (form.get(k) or "").strip()
        if form.get(k + "_on") == "1" and _HEX.fullmatch(v):
            s[k] = v.lower()
    if form.get("corners") in ("square", "round"):
        s["corners"] = form["corners"]
    for k in ("bg_fit", "panel_fit"):
        if form.get(k) in UI_FITS and form.get(k) != "fill":
            s[k] = form[k]
    for k, lo, hi in (("bg_dim", 0, 90), ("panel_see", 0, 70), ("panel_dim", 0, 90)):
        try:
            v = int(form.get(k) or 0)
            if v:
                s[k] = max(lo, min(hi, v))
        except ValueError:
            pass
    if form.get("blur") == "1":
        s["blur"] = True
    for role in UI_ROLES:
        fam = (form.get(f"rf_{role}") or "").strip()
        if re.fullmatch(r"[A-Za-z0-9 ._-]{1,40}", fam):
            s[f"rf_{role}"] = fam
            try:
                w = int(form.get(f"rw_{role}") or 400)
                s[f"rw_{role}"] = w if w in UI_WEIGHTS else 400
            except ValueError:
                s[f"rw_{role}"] = 400
    if form.get("caps") == "1":
        s["caps"] = True
    return s


def _ui_css(s: dict) -> str:
    """The CSS for the saved look. Empty when everything is at its default."""
    root, rules, R = [], [], ":root:not(#ssr)"   # the :not(#id) outranks the theme rules in app.css
    if s.get("font"):
        root.append(f'--bs-font-sans-serif: "{s["font"]}", "Segoe UI", system-ui, -apple-system, sans-serif')
    for key, var in (("text", "--text-primary"), ("text", "--text-secondary"), ("muted", "--text-muted"),
                     ("accent", "--focus-color"), ("bg", "--bg-primary"), ("panel", "--bg-secondary")):
        if s.get(key):
            root.append(f"{var}: {s[key]}")
    if s.get("accent"):
        h = s["accent"]
        root.append(f"--focus-shadow: rgba({int(h[1:3], 16)}, {int(h[3:5], 16)}, {int(h[5:7], 16)}, .3)")
    if root:
        rules.append(R + " { " + "; ".join(root) + "; }")
    if s.get("scale"):
        rules.append(f"html {{ font-size: {s['scale']}%; }}")
    for role, (_, sel) in UI_ROLES.items():   # fonts installed on the device, by name (no files are sent)
        if s.get(f"rf_{role}"):
            rules.append(f'{sel} {{ font-family: "{s[f"rf_{role}"]}", var(--bs-font-sans-serif) !important; '
                         f'font-weight: {s.get(f"rw_{role}", 400)} !important; }}')
    if s.get("caps"):
        rules.append(f"{UI_ROLES['titles'][1]}, {UI_ROLES['buttons'][1]} {{ text-transform: uppercase; letter-spacing: .03em; }}")
        rules.append(f"{UI_ROLES['tooltips'][1]}, .tooltip * {{ text-transform: none !important; letter-spacing: normal; }}")
    if s.get("heading"):
        rules.append(f"h1, h2, h3, .card-title, .t-det-name {{ color: {s['heading']} !important; }}")
    if s.get("link"):
        rules.append(f"a:not(.btn):not(.nav-link):not(.t-btn):not(.navbar-brand):not(.m-tab):not(.today-cover) {{ color: {s['link']}; }}")
    if s.get("btn_text"):
        rules.append(f".btn, .t-btn, .t-hd-btn, #btnNew, .topbar .nav-link, .theme-toggle-wrapper, .bell-btn, .m-tab, "
                     f".warn-bar-btn, .bell-arch {{ color: {s['btn_text']} !important; }}")
    tip = []
    if s.get("tip_text"):
        tip.append(f"--bs-tooltip-color: {s['tip_text']}")
    if s.get("tip_bg"):
        tip.append(f"--bs-tooltip-bg: {s['tip_bg']}")
    if tip:
        rules.append(".tooltip.hx-tip, " + R + " .hx-tip { " + "; ".join(tip) + "; }")
    if s.get("corners"):
        r = "4px" if s["corners"] == "square" else "22px"
        rules.append(f".card, .btn, .t-btn, .t-hd-btn, #btnNew, .form-control, .form-select, .t-filter-chip, .alert, "
                     f".bell-panel, .today-tile, .bell-btn, .topbar .nav-link, .m-back {{ border-radius: {r} !important; }}")
    bg = _ui_background_file()
    if bg:
        v = int(os.path.getmtime(bg))
        dim = s.get("bg_dim", 0) / 100
        fit = UI_FITS.get({"contain": "fit"}.get(s.get("bg_fit", ""), s.get("bg_fit", "")), UI_FITS["fill"])[1]
        rules.append(f"body {{ background: linear-gradient(rgba(0,0,0,{dim}), rgba(0,0,0,{dim})), url('/ui/background?v={v}') "
                     f"{fit} fixed, var(--bg-primary) !important; }}")
        see = s.get("panel_see", 0)
        if see or s.get("blur"):
            blur = "backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);" if s.get("blur") else ""
            rules.append(f".card, .t-sidebar, .topbar, .t-item, .today-tile, .t-det-hd {{ background-color: "
                         f"color-mix(in srgb, var(--bg-secondary) {100 - see}%, transparent) !important; {blur} }}")
            rules.append(".t-shell, .t-main { background: transparent !important; }")
    panel = _ui_picture("panel")
    if panel:
        v, dim = int(os.path.getmtime(panel)), s.get("panel_dim", 0) / 100
        fit = UI_FITS.get(s.get("panel_fit", ""), UI_FITS["fill"])[1]
        rules.append(f".card, .t-sidebar, .topbar, .bell-panel, .today-tile {{ background: linear-gradient(rgba(0,0,0,{dim}), "
                     f"rgba(0,0,0,{dim})), url('/ui/panel?v={v}') {fit}, var(--bg-secondary) !important; }}")
    return "\n".join(rules)


@app.route("/ui/background")
@app.route("/ui/panel")
def ui_background():
    """Serve the uploaded page or panel picture (the URL decides which)."""
    path = _ui_picture("panel" if request.path.endswith("/panel") else "page")
    if not path:
        return Response("", status=404)
    return send_file(path, max_age=86400)


@app.route("/api/ui/preview", methods=["POST"])
def ui_preview():
    """CSS for the settings currently in the form (live preview while editing)."""
    return Response(_ui_css(_ui_clean(request.form)), mimetype="text/css")


@app.route("/logout", methods=["POST"])
def logout():
    """Sign out and go back to the sign-in page."""
    session.clear()
    return redirect(url_for("login"))


# ── Small file helpers ────────────────────────────────────────────────────────
def read_text(path: str) -> str:
    """Whole text file as a string; '' when it doesn't exist or can't be read. Bad bytes become U+FFFD."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def write_text(path: str, content: str) -> None:
    """Write text with plain \\n line endings (browsers send \\r\\n from textareas)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    content = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def ensure_data_dirs(ensure_downloads: bool = False) -> None:
    """Create the config and tasks folders (and the downloads folder when asked) if they are missing."""
    for d in (CONFIG_ROOT, TASKS_ROOT) + ((DOWNLOADS_ROOT,) if ensure_downloads else ()):
        os.makedirs(d, exist_ok=True)


def slugify(name: str) -> str:
    """Turn a task name into a folder name: lower case, a-z/0-9 and dashes, max 80 characters."""
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:80] or "task"


_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")


def is_valid_slug(slug: str) -> bool:
    """True when a name is a safe task folder name (blocks '..' and anything outside a-z0-9._-)."""
    return bool(slug) and bool(_SLUG_RE.match(slug)) and ".." not in slug


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _tail_lines(path: str, n: int) -> list:
    """Last n lines of a (possibly large) text file."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size, block, data = f.tell(), 65536, b""
            while size > 0 and data.count(b"\n") <= n:
                step = min(block, size)
                size -= step
                f.seek(size)
                data = f.read(step) + data
        return data.decode("utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


def _count_file_lines(path: str) -> int:
    """Number of lines in a file, read in chunks so big URL lists are cheap. 0 when missing."""
    try:
        with open(path, "rb") as f:
            return sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(1 << 16), b""))
    except OSError:
        return 0


def _get_tool_version(dist: str) -> str:
    """Installed version of a Python package such as gallery-dl or yt-dlp, or 'not installed'."""
    try:
        from importlib.metadata import version
        return version(dist.replace("-", "_") if dist == "gallery-dl" else dist)
    except Exception:
        try:
            from importlib.metadata import version
            return version(dist)
        except Exception:
            return "not installed"


def _archived_logs_dir(task_folder: str) -> str:
    """Folder inside a task where older logs are kept."""
    return os.path.join(task_folder, ARCHIVED_LOGS_DIRNAME)


# ── Portable paths ───────────────────────────────────────────────────────────
# Task commands store "%APPDIR%" instead of the drive path, so the whole
# folder can move (other drive, USB stick with a different letter).
APP_ROOT = (os.environ.get("SSR_ROOT")
                  or os.path.dirname(os.path.abspath(CONFIG_ROOT))).replace("\\", "/").rstrip("/")
ROOT_TOKEN = "%APPDIR%"


def _expand_root(value: str) -> str:
    """Replace the %APPDIR% placeholder with the app's current folder (non-strings pass through)."""
    if not isinstance(value, str):
        return value
    return value.replace(ROOT_TOKEN, APP_ROOT)


def _to_portable(path: str) -> str:
    """'<folder>/downloads' -> '%APPDIR%/downloads' (only for paths inside the app folder)."""
    p = (path or "").replace("\\", "/")
    if p.lower().startswith(APP_ROOT.lower() + "/") or p.lower() == APP_ROOT.lower():
        return ROOT_TOKEN + p[len(APP_ROOT):]
    return path


def _portable_cmd(parts: list) -> list:
    """Make a stored command runnable from wherever the app folder is now."""
    parts = [_expand_root(p) for p in parts]
    if parts and os.path.basename(parts[0]).lower() in ("gallery-dl", "gallery-dl.exe"):
        # gallery-dl.exe has the Python path baked in; the module works from any folder.
        parts = [sys.executable, "-m", "gallery_dl"] + parts[1:]
    for i, p in enumerate(parts[:-1]):   # a config path from an older location -> the current one
        if p in ("-c", "--config") and parts[i + 1].replace("\\", "/").endswith("/gallery-dl.conf") \
                and not os.path.exists(parts[i + 1]):
            parts[i + 1] = CONFIG_FILE
    return parts



# ── OAuth sites (shared login cache per site) ───────────────────────────────────
OAUTH_SITES = {"deviantart": "DeviantArt", "flickr": "Flickr", "pixiv": "Pixiv", "reddit": "Reddit",
               "smugmug": "SmugMug", "tumblr": "Tumblr"}
OAUTH_STDIN_SITES = {"pixiv"}   # these ask for a code to be typed instead of a browser redirect


def _oauth_cache_path(site: str) -> str:
    """Where gallery-dl keeps the OAuth login for a site (shared by all tasks using it)."""
    return os.path.join(CONFIG_ROOT, "oauth_cache", f"{site}.sqlite3")


def _cache_has_token(path: str) -> bool:
    """True when a gallery-dl cache file holds a saved login (opened read-only)."""
    if not os.path.exists(path):
        return False
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return con.execute("SELECT COUNT(*) FROM data").fetchone()[0] > 0
        finally:
            con.close()
    except sqlite3.Error:
        return False


# ── Task list ───────────────────────────────────────────────────────────────────
_TASKS_CACHE = {"at": 0.0, "tasks": None}
_TASKS_LOCK = threading.Lock()


def _invalidate_task_cache() -> None:
    """Forget the cached task list so the next load_tasks() re-reads the folders."""
    _TASKS_CACHE["at"] = 0.0


def _task_info(slug: str) -> dict:
    """Everything the pages show about one task, read from the small files in its folder
    (name.txt, command.txt, cron.txt, lock/paused/error markers, ...).
    """
    tf = os.path.join(TASKS_ROOT, slug)
    p = lambda n: os.path.join(tf, n)
    command = read_text(p("command.txt")).strip() or "gallery-dl --input-file urls.txt"
    schedule = read_text(p("cron.txt")).strip()
    if os.path.exists(p("lock")):
        status = "running"
    elif os.path.exists(p("paused")):
        status = "paused"
    elif os.path.exists(p("error")):
        status = "error"
    else:
        status = "idle"
    next_run = None
    if schedule and croniter.is_valid(schedule):
        try:
            next_run = croniter(schedule, dt.datetime.now()).get_next(dt.datetime).isoformat(timespec="seconds")
        except Exception:
            next_run = None
    oauth_site = read_text(p("oauth_site.txt")).strip()
    return {
        "slug": slug, "id": slug, "name": read_text(p("name.txt")).strip() or slug,
        "schedule": schedule, "next_run": next_run, "status": status,
        "last_run": read_text(p("last_run.txt")).strip(), "command": command,
        "destination": _task_destination(command), "url_count": _count_file_lines(p("urls.txt")),
        "has_archive": os.path.exists(p("archive.sqlite")), "has_cookies": os.path.exists(p("cookies.txt")),
        "archived": os.path.exists(p("archived")),
        "last_error": _ANSI_RE.sub("", read_text(p("last_error.txt"))).strip() if status == "error" else "",
        "timeout": read_text(p("timeout.txt")).strip(),
        "move_to": read_text(p("move_to.txt")).strip(),
        "oauth_site": oauth_site if oauth_site in OAUTH_SITES else "",
        "oauth_authenticated": oauth_site in OAUTH_SITES and _cache_has_token(_oauth_cache_path(oauth_site)),
    }


def load_tasks() -> list:
    """All tasks (one dict each, see _task_info), sorted by folder name. Cached for 2 seconds
    because the page polls often.
    """
    with _TASKS_LOCK:
        if _TASKS_CACHE["tasks"] is not None and time.time() - _TASKS_CACHE["at"] < 2:
            return list(_TASKS_CACHE["tasks"])
        ensure_data_dirs()
        tasks = [_task_info(s) for s in sorted(os.listdir(TASKS_ROOT))
                 if os.path.isdir(os.path.join(TASKS_ROOT, s)) and is_valid_slug(s)]
        _TASKS_CACHE.update(at=time.time(), tasks=tasks)
        return list(tasks)


# ── How many tasks may run at once ──────────────────────────────────────────────
_MAX_FILE = os.path.join(CONFIG_ROOT, "task_concurrent_max.txt")
_slot_cond = threading.Condition()
_tasks_running = 0
_tasks_queued = 0
try:
    _task_max_concurrent = max(1, min(50, int(read_text(_MAX_FILE).strip() or 5)))
except ValueError:
    _task_max_concurrent = 5


def _set_task_max_concurrent(n: int) -> None:
    """Change how many tasks may run at once (1-50), save it, and wake any waiting task."""
    global _task_max_concurrent
    with _slot_cond:
        _task_max_concurrent = max(1, min(50, int(n)))
        write_text(_MAX_FILE, str(_task_max_concurrent))
        _slot_cond.notify_all()


def _acquire_slot() -> None:
    """Block until a run slot is free, then take it. Tasks over the limit wait here (shown as 'queued')."""
    global _tasks_running, _tasks_queued
    with _slot_cond:
        _tasks_queued += 1
        while _tasks_running >= _task_max_concurrent:
            _slot_cond.wait()
        _tasks_queued -= 1
        _tasks_running += 1


def _release_slot() -> None:
    """Give a run slot back and let one waiting task start."""
    global _tasks_running
    with _slot_cond:
        _tasks_running = max(0, _tasks_running - 1)
        _slot_cond.notify()


# ── Schedules ───────────────────────────────────────────────────────────────────
_scheduler = BackgroundScheduler(daemon=True)


def _reschedule_task(slug: str, cron: str) -> None:
    """Add or replace a task's cron schedule in the background scheduler."""
    try:
        _scheduler.add_job(_scheduled_run, CronTrigger.from_crontab(cron), args=[slug], id=f"task:{slug}",
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=300)
    except ValueError:
        log.warning("Bad schedule for %s: %s", slug, cron)


def _unschedule_task(slug: str) -> None:
    """Remove a task's schedule (no error if it had none)."""
    try:
        _scheduler.remove_job(f"task:{slug}")
    except Exception:
        pass


def _scheduled_run(slug: str) -> None:
    """Called by the scheduler: start the task, skipping archived ones. A start that fails for another
    reason than 'already running' is noted in the task log and the message bell.
    """
    if os.path.exists(os.path.join(TASKS_ROOT, slug, "archived")):
        return  # archived tasks are kept but never run on their schedule
    ok, msg = _start_task(slug)
    if not ok and "already running" not in msg:
        with open(os.path.join(TASKS_ROOT, slug, "logs.txt"), "a", encoding="utf-8") as f:
            f.write(f"\n{APP_NAME}: scheduled run skipped - {msg}\n")
        name = read_text(os.path.join(TASKS_ROOT, slug, "name.txt")).strip() or slug
        _add_message("warn", f"Scheduled run skipped: {name}", msg, slug)


def _load_schedules() -> None:
    """Register the schedule of every task at start-up."""
    for t in load_tasks():
        if t["schedule"] and croniter.is_valid(t["schedule"]):
            _reschedule_task(t["slug"], t["schedule"])


# ── Logs ────────────────────────────────────────────────────────────────────────
_ARCHIVED_LOG_RE = re.compile(r"^logs-(\d{4}-\d{2}-\d{2}T\d{6})\.txt$")
_ERRLINE_RE = re.compile(r"\[error\]|\[warning\]|traceback|exception|failed to download", re.I)


def _rotate_logs(task_folder: str) -> None:
    """Before a run: move logs.txt into the task's log archive and keep only the newest few."""
    src = os.path.join(task_folder, "logs.txt")
    if not os.path.exists(src) or os.path.getsize(src) == 0:
        return
    adir = _archived_logs_dir(task_folder)
    os.makedirs(adir, exist_ok=True)
    try:
        os.replace(src, os.path.join(adir, dt.datetime.now().strftime("logs-%Y-%m-%dT%H%M%S.txt")))
    except OSError:
        return
    old = sorted(n for n in os.listdir(adir) if _ARCHIVED_LOG_RE.match(n))
    for n in old[:-KEEP_ARCHIVED_LOGS]:
        try:
            os.remove(os.path.join(adir, n))
        except OSError:
            pass


def _errors_from_log(path: str, keep: int = 30) -> str:
    """The last error/warning lines of a log, used as the task's 'last error' text."""
    lines = [_ANSI_RE.sub("", l) for l in _tail_lines(path, 3000) if _ERRLINE_RE.search(l)]
    return "\n".join(lines[-keep:]) or "gallery-dl ended with an error (see the log)."


def _record_run(task_folder: str, success: bool, duration: float, stopped: bool) -> None:
    """Append one line (time, success, duration, stopped) to run_history.jsonl, keeping the last 200."""
    path = os.path.join(task_folder, "run_history.jsonl")
    line = json.dumps({"ts": dt.datetime.now().isoformat(timespec="seconds"), "success": success,
                       "duration": round(duration, 1), "stopped": stopped})
    lines = (read_text(path).splitlines() + [line])[-200:]
    write_text(path, "\n".join(lines) + "\n")


def _task_oauth_args(parts: list, task_folder: str) -> list:
    """Tasks with an OAuth site use that site's shared login cache."""
    site = read_text(os.path.join(task_folder, "oauth_site.txt")).strip()
    if site in OAUTH_SITES and not any(p == "--cache-file" or p.startswith("--cache-file=") for p in parts):
        os.makedirs(os.path.dirname(_oauth_cache_path(site)), exist_ok=True)
        parts = parts[:1] + ["--cache-file", _oauth_cache_path(site)] + parts[1:]
    return parts


# ── Running a task ──────────────────────────────────────────────────────────────
def run_task_background(task_folder: str, input_file: Optional[str] = None) -> None:
    """Run one task to the end (in its own thread). Waits for a free slot, builds the gallery-dl
    command from command.txt, streams its output into logs.txt, then records the result: error file,
    run report, notifications, ComicInfo, moving finished items, a Kavita rescan and auto-retry.

    input_file replaces the URL list (used by 'Retry failed' and auto-retry).
    The lock file was created by _start_task; it is always removed here at the end.
    """
    p = lambda n: os.path.join(task_folder, n)
    lock_path, pid_path, stopped_path, logs_path = p("lock"), p("pid"), p("stopped"), p("logs.txt")
    _acquire_slot()
    ran_to_end = False
    was_stopped = False
    try:
        if os.path.exists(stopped_path) and not os.path.exists(pid_path):   # stopped while queued
            for n in (stopped_path, p("stop_reason.txt")):
                try:
                    os.remove(n)
                except OSError:
                    pass
            with open(logs_path, "a", encoding="utf-8") as f:
                f.write("\nTask removed from the queue before it started.\n")
            return
        ensure_data_dirs(ensure_downloads=True)
        _rotate_logs(task_folder)
        _rotate_debug_log(task_folder)
        for n in ("error", "last_error.txt"):
            try:
                os.remove(p(n))
            except OSError:
                pass
        if not os.path.exists(p("urls.txt")):
            write_text(logs_path, "urls.txt is missing - edit the task and add URLs.\n")
            return

        parts = _split_cmd(read_text(p("command.txt")).strip() or "gallery-dl --input-file urls.txt")
        parts = _task_oauth_args(parts, task_folder)
        parts = _portable_cmd(parts)
        retry_note = ""
        if input_file:   # "Retry failed": same command, a different URL list
            for i, part in enumerate(parts):
                if part in ("-i", "--input-file") and i + 1 < len(parts):
                    parts[i + 1] = input_file
                elif part.startswith("--input-file="):
                    parts[i] = "--input-file=" + input_file
            retry_note = f"{APP_NAME}: retrying {_count_file_lines(p(input_file))} failed URL(s) from {input_file}\n"
        if "gallery_dl" in parts[:3] or os.path.basename(parts[0]).lower().startswith("gallery-dl"):
            if _library_settings().get("comicinfo") and ({"--cbz", "--zip"} & set(parts)) and "--write-info-json" not in parts:
                parts.insert(1 if "gallery_dl" not in parts[:3] else parts.index("gallery_dl") + 1, "--write-info-json")
            parts += ["-c", _debug_overlay(task_folder)]   # last, so it wins over gallery-dl.conf

        try:
            timeout = int(read_text(p("timeout.txt")).strip() or 0) or None
        except ValueError:
            timeout = None
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        started = dt.datetime.now()
        timed_out = False
        with open(logs_path, "a", encoding="utf-8") as logf:
            logf.write(f"\n==== Run at {started.isoformat()} ====\n")
            logf.write(f"{APP_NAME}: using config {CONFIG_FILE} (exists={os.path.exists(CONFIG_FILE)})\n")
            if retry_note:
                logf.write(retry_note)
            logf.write("$ " + " ".join(parts) + "\n\n")
            logf.flush()
            proc = subprocess.Popen(parts, cwd=task_folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=env, creationflags=CREATE_NO_WINDOW)
            write_text(pid_path, str(proc.pid))
            pump = threading.Thread(target=_pump_output, args=(proc.stdout, logf, p("run_events.jsonl")), daemon=True)
            pump.start()
            try:
                returncode = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                returncode = proc.wait()
                timed_out = True
            pump.join(timeout=30)
            if timed_out:
                logf.write(f"\nTask killed: it ran longer than its {timeout}s timeout.\n")

        duration = (dt.datetime.now() - started).total_seconds()
        write_text(p("last_run.txt"), started.isoformat(timespec="seconds"))
        was_stopped = os.path.exists(stopped_path)
        stop_reason = read_text(p("stop_reason.txt")).strip()
        for n in (stopped_path, p("stop_reason.txt")):
            try:
                os.remove(n)
            except OSError:
                pass
        if was_stopped:
            try:
                _cleanup_partial(task_folder, parts)
            except Exception:
                log.warning("Partial-gallery cleanup failed for %s", task_folder, exc_info=True)

        success = returncode == 0 and not timed_out
        with open(logs_path, "a", encoding="utf-8") as logf:
            if success:
                logf.write("\nTask finished successfully.\n")
            elif was_stopped:
                paused_note = " It was paused - unpause it when there is space." if os.path.exists(p("paused")) else ""
                logf.write(f"\nTask stopped: {stop_reason}.{paused_note}\n" if stop_reason else "\nTask stopped.\n")
            elif timed_out:
                logf.write(f"\nTask timed out after {timeout}s.\n")
            else:
                logf.write(f"\nTask exited with code {returncode}.\n")
        if not success and not was_stopped:
            Path(p("error")).touch()
            write_text(p("last_error.txt"), f"Timed out after {timeout}s." if timed_out else _errors_from_log(logs_path))
        _record_run(task_folder, success, duration, was_stopped)
        try:
            _save_run_report(task_folder, {"exit_code": returncode, "stopped_by_user": was_stopped and not stop_reason,
                                           "stop_reason": stop_reason, "retry": bool(input_file)})
        except Exception:
            log.warning("Could not save run report for %s", task_folder, exc_info=True)
        name = read_text(p("name.txt")).strip() or os.path.basename(task_folder)
        if success:
            _notify("finish", f"Finished: {name}", f"{name} finished in {_fmt_duration(duration)}.", slug=os.path.basename(task_folder))
        elif not was_stopped:
            _notify("fail", f"Failed: {name}", f"{name} ended with an error after {_fmt_duration(duration)}. Open {APP_NAME} to see the log.", slug=os.path.basename(task_folder))
        ran_to_end = not was_stopped
        if success:
            try:
                os.remove(p("stall_count.txt"))
            except OSError:
                pass
        try:
            _add_comicinfo(task_folder)
        except Exception:
            log.warning("ComicInfo step failed for %s", task_folder, exc_info=True)
        if not was_stopped:
            _move_finished(task_folder)
            _library_rescan()
        _maybe_auto_retry(task_folder, input_file, was_stopped)
    except Exception as exc:
        log.exception("Task run failed: %s", task_folder)
        with open(logs_path, "a", encoding="utf-8") as f:
            f.write(f"\nERROR while running task: {exc}\n")
        Path(p("error")).touch()
        write_text(p("last_error.txt"), str(exc))
    finally:
        _release_slot()
        for n in (lock_path, pid_path):
            try:
                os.remove(n)
            except OSError:
                pass
        _invalidate_task_cache()
        if ran_to_end and not _any_task_running():
            _notify("all_done", f"All {APP_NAME} tasks finished", "Nothing is running or queued any more.")


# ── Auto-retry failed URLs ────────────────────────────────────────────────────
AUTO_RETRY_FILE = os.path.join(CONFIG_ROOT, "auto_retry.json")
_AUTO_RETRY_DEFAULTS = {"tries": 2, "wait_min": 10}


def _auto_retry_settings() -> dict:
    """Auto-retry settings from config/auto_retry.json merged over the defaults (tries, wait_min)."""
    s = dict(_AUTO_RETRY_DEFAULTS)
    try:
        s.update(json.loads(read_text(AUTO_RETRY_FILE) or "{}"))
    except ValueError:
        pass
    return s


def _maybe_auto_retry(task_folder: str, input_file: Optional[str], was_stopped: bool) -> None:
    """After a run: if some URLs failed, try them again later (up to N times). A normal run resets the count."""
    counter = os.path.join(task_folder, "auto_retry_count.txt")
    s = _auto_retry_settings()
    try:
        n = int(read_text(counter) or 0) if input_file else 0
    except ValueError:
        n = 0
    failed = [] if was_stopped else _failed_urls(task_folder)
    slug = os.path.basename(task_folder)
    if failed and n < int(s.get("tries") or 0) and not os.path.exists(os.path.join(task_folder, "archived")):
        write_text(counter, str(n + 1))
        write_text(os.path.join(task_folder, "retry_urls.txt"), "\n".join(failed) + "\n")
        wait = max(1, int(s.get("wait_min") or 10))
        _scheduler.add_job(_auto_retry_run, "date", run_date=dt.datetime.now() + dt.timedelta(minutes=wait), args=[slug],
                           id=f"retry:{slug}", replace_existing=True)
        name = read_text(os.path.join(task_folder, "name.txt")).strip() or slug
        _add_message("info", f"Auto-retry planned: {name}",
                     f"{len(failed)} failed URL(s) will be tried again in {wait} min (try {n + 1} of {s['tries']}).", slug)
    else:
        try:
            os.remove(counter)
        except OSError:
            pass


def _auto_retry_run(slug: str) -> None:
    """Scheduled by _maybe_auto_retry: run the task again with only its failed URLs."""
    tf = os.path.join(TASKS_ROOT, slug)
    if not os.path.isdir(tf) or os.path.exists(os.path.join(tf, "archived")):
        return
    ok, msg = _start_task(slug, input_file="retry_urls.txt")
    if not ok and "already running" not in msg:
        _add_message("warn", f"Auto-retry skipped: {read_text(os.path.join(tf, 'name.txt')).strip() or slug}", msg, slug)


# ── Watchdog settings: stall restart + resume after restart ──────────────────
WATCHDOG_FILE = os.path.join(CONFIG_ROOT, "watchdog.json")
_WATCHDOG_DEFAULTS = {"stall_min": 15, "stall_restarts": 2, "resume": True}


def _watchdog_settings() -> dict:
    """Stall/resume settings from config/watchdog.json merged over the defaults."""
    s = dict(_WATCHDOG_DEFAULTS)
    try:
        s.update(json.loads(read_text(WATCHDOG_FILE) or "{}"))
    except ValueError:
        pass
    return s


def _stall_guard() -> None:
    """Restart a running task whose log hasn't changed for stall_min minutes (up to stall_restarts times)."""
    s = _watchdog_settings()
    limit = float(s.get("stall_min") or 0)
    if limit <= 0 or not os.path.isdir(TASKS_ROOT):
        return
    for slug in os.listdir(TASKS_ROOT):
        tf = os.path.join(TASKS_ROOT, slug)
        if not (os.path.exists(os.path.join(tf, "lock")) and os.path.exists(os.path.join(tf, "pid"))):
            continue   # not running (or still queued)
        try:
            idle = time.time() - os.path.getmtime(os.path.join(tf, "logs.txt"))
        except OSError:
            continue
        if idle < limit * 60:
            continue
        name = read_text(os.path.join(tf, "name.txt")).strip() or slug
        try:
            n = int(read_text(os.path.join(tf, "stall_count.txt")) or 0)
        except ValueError:
            n = 0
        if n < int(s.get("stall_restarts") or 0):
            write_text(os.path.join(tf, "stall_count.txt"), str(n + 1))
            _stop_task(slug, reason=f"no progress for {limit:g} min - restarting it")
            _scheduler.add_job(_start_task, "date", run_date=dt.datetime.now() + dt.timedelta(seconds=20), args=[slug],
                               id=f"stall:{slug}", replace_existing=True)
            _add_message("warn", f"Stalled, restarted: {name}",
                         f"No progress for {limit:g} min. Restarted it (restart {n + 1} of {s['stall_restarts']}).", slug)
        else:
            _stop_task(slug, reason=f"no progress for {limit:g} min - gave up after {n} restart(s)")
            _add_message("error", f"Stalled, stopped: {name}",
                         f"No progress for {limit:g} min after {n} restart(s). Stopped it - check its log.", slug)


def _resume_interrupted(slugs: list) -> None:
    """At start-up: restart the tasks that were running when the app was closed."""
    started = [s for s in slugs if _start_task(s)[0]]
    if started:
        _add_message("info", f"Resumed {len(started)} interrupted task(s)",
                     ", ".join(started[:10]) + (" …" if len(started) > 10 else ""), started[0] if len(started) == 1 else "")


# ── Move finished galleries ──────────────────────────────────────────────────
def _move_finished(task_folder: str) -> None:
    """After a run: move this run's completed galleries (packed file or folder) to the task's 'move to' folder."""
    target = _expand_root(read_text(os.path.join(task_folder, "move_to.txt")).strip())
    if not target:
        return
    run = _parse_run(task_folder)
    if not run:
        return
    moved, problems = 0, []
    for it in run["items"]:
        if it.get("status") != "done" or not it.get("folder"):
            continue
        pack = it.get("pack") or {}
        src = os.path.join(os.path.dirname(it["folder"]), pack["name"]) if pack.get("exists") else it["folder"]
        if not os.path.exists(src):
            continue
        dest = os.path.join(target, os.path.basename(src))
        try:
            os.makedirs(target, exist_ok=True)
            if os.path.exists(dest):
                problems.append(f"{os.path.basename(src)} (already there)")
                continue
            shutil.move(_long_path(src), _long_path(dest))
            moved += 1
        except OSError as exc:
            problems.append(f"{os.path.basename(src)} ({exc})")
    if moved or problems:
        slug = os.path.basename(task_folder)
        name = read_text(os.path.join(task_folder, "name.txt")).strip() or slug
        text = f"Moved {moved} finished item(s) to {target}." + (f" Not moved: {'; '.join(problems[:5])}" if problems else "")
        _add_message("warn" if problems else "ok", f"Moved finished downloads: {name}", text, slug)


# ── Reading library: ComicInfo.xml in each CBZ + rescan (Kavita) ────────────
LIBRARY_FILE = os.path.join(CONFIG_ROOT, "library.json")
_LIBRARY_DEFAULTS = {"comicinfo": True, "kavita_url": "", "kavita_key": ""}
_LANG_CODES = {"english": "en", "japanese": "ja", "chinese": "zh", "korean": "ko", "spanish": "es", "french": "fr",
               "german": "de", "russian": "ru", "portuguese": "pt", "italian": "it", "thai": "th", "vietnamese": "vi"}


def _library_settings() -> dict:
    """Reading-library settings from config/library.json merged over the defaults
    (ComicInfo on/off, Kavita address and key, comics folder, organise options).
    """
    s = dict(_LIBRARY_DEFAULTS)
    try:
        s.update(json.loads(read_text(LIBRARY_FILE) or "{}"))
    except ValueError:
        pass
    return s


def _as_list(v) -> list:
    """Always a list of strings: None/'' -> [], a single value -> [value], a list -> its items."""
    if not v:
        return []
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]


def _comicinfo_xml(meta: dict, url: str = "", pages: int = 0) -> str:
    """Build ComicInfo.xml (read by Kavita, Komga and most comic readers) from gallery-dl's gallery metadata."""
    from xml.sax.saxutils import escape
    title = str(meta.get("title") or meta.get("title_en") or meta.get("gallery_title") or meta.get("name") or "").strip()
    lang = str(meta.get("lang") or "").strip() or _LANG_CODES.get(str(meta.get("language") or "").lower(), "")
    fields = [
        ("Series", _meta_from_filename(title)["title"] if title else ""), ("Title", title),
        ("LocalizedSeries", str(meta.get("title_ja") or "").strip()),
        ("Writer", ", ".join(_as_list(meta.get("artist") or meta.get("author") or meta.get("artists")))),
        ("Penciller", ", ".join(_as_list(meta.get("artist") or meta.get("artists")))),
        ("Teams", ", ".join(_as_list(meta.get("group") or meta.get("groups")))),
        ("Characters", ", ".join(_as_list(meta.get("characters")))),
        ("Genre", ", ".join(_as_list(meta.get("parody") or meta.get("parodies")))),
        ("Tags", ", ".join(_as_list(meta.get("tags")))),
        ("LanguageISO", lang),
        ("PageCount", str(meta.get("count") or pages or "")),
        ("Web", url),
    ]
    body = "".join(f"  <{k}>{escape(v)}</{k}>\n" for k, v in fields if v)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n' + body + "</ComicInfo>\n")


def _put_comicinfo(archive: str, xml: str) -> bool:
    """Add ComicInfo.xml to a .cbz/.zip unless it already has one."""
    with zipfile.ZipFile(_long_path(archive), "a") as z:
        if any(n.lower() == "comicinfo.xml" for n in z.namelist()):
            return False
        z.writestr("ComicInfo.xml", xml)
    return True


THUMBS_DIR = os.path.join(os.path.dirname(TASKS_ROOT.rstrip("/\\")), "cache", "thumbs")
THUMBS_KEEP_DAYS = 7
_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")


def _thumb_key(archive_name: str) -> str:
    """File name (without extension) of the saved cover for an archive: a short hash of its name."""
    return hashlib.sha1(os.path.basename(archive_name).encode("utf-8")).hexdigest()[:20]


def _save_thumb(archive: str) -> None:
    """Keep the first page of a new archive as its cover for the Today page (kept 7 days)."""
    try:
        with zipfile.ZipFile(_long_path(archive)) as z:
            pages = sorted(n for n in z.namelist() if n.lower().endswith(_IMG_EXT))
            if not pages:
                return
            os.makedirs(THUMBS_DIR, exist_ok=True)
            ext = os.path.splitext(pages[0])[1].lower()
            with open(os.path.join(THUMBS_DIR, _thumb_key(archive) + ext), "wb") as f:
                f.write(z.read(pages[0]))
    except (OSError, zipfile.BadZipFile):
        pass


def _add_comicinfo(task_folder: str) -> None:
    """After a run: put ComicInfo.xml into each packed gallery, then remove the info.json gallery-dl left behind."""
    run = _parse_run(task_folder)
    if not run:
        return
    for it in run["items"]:
        folder = it.get("folder")
        if not folder:
            continue
        info = os.path.join(folder, "info.json")
        if not os.path.exists(_long_path(info)):
            continue
        pack = it.get("pack") or {}
        archive = os.path.join(os.path.dirname(folder), pack["name"]) if pack.get("exists") else ""
        if archive and it.get("status") == "done":
            _save_thumb(archive)
        if archive and it.get("status") == "done" and _library_settings().get("comicinfo"):
            try:
                meta = json.loads(read_text(_long_path(info)) or "{}")
                _put_comicinfo(archive, _comicinfo_xml(meta, it.get("url") or "", it.get("files") or 0))
            except (OSError, ValueError, zipfile.BadZipFile):
                log.warning("Could not add ComicInfo.xml to %s", archive, exc_info=True)
        if archive or it.get("status") in ("skipped", "empty"):
            try:   # the folder only held info.json (files are in the archive, or were skipped)
                os.remove(_long_path(info))
                if not os.listdir(_long_path(folder)):
                    os.rmdir(_long_path(folder))
            except OSError:
                pass


_NAME_LANG_RE = re.compile(r"\[(" + "|".join(_LANG_CODES) + r")\]", re.I)


def _meta_from_filename(stem: str) -> dict:
    """Best-effort details from a name like '123 (Event) [Artist] Title (Series) [English] {Group}'."""
    meta = {}
    m = _NAME_LANG_RE.search(stem)
    if m:
        meta["language"] = m.group(1)
    artist = re.search(r"\[([^\]]+)\]", stem)
    if artist and artist.group(1).lower() not in _LANG_CODES:
        meta["artist"] = [artist.group(1).strip()]
    title = re.sub(r"^\d+\s+", "", stem)
    title = re.sub(r"\[[^\]]*\]|\{[^}]*\}|^\([^)]*\)\s*", " ", title)
    meta["title"] = re.sub(r"\s+", " ", title).strip(" -_") or stem
    return meta


def _backfill_comicinfo(folder: str) -> None:
    """Add ComicInfo.xml (from the file name) to every .cbz/.zip in a folder that has none. Runs in the background."""
    added = had = bad = 0
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith((".cbz", ".zip")):
            continue
        path = os.path.join(folder, name)
        try:
            with zipfile.ZipFile(_long_path(path)) as z:
                pages = sum(1 for n in z.namelist() if n.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")))
            if _put_comicinfo(path, _comicinfo_xml(_meta_from_filename(os.path.splitext(name)[0]), "", pages)):
                added += 1
            else:
                had += 1
        except (OSError, zipfile.BadZipFile):
            bad += 1
    _add_message("warn" if bad else "ok", "ComicInfo added to existing files",
                 f"{folder}: added to {added}, {had} already had one" + (f", {bad} could not be opened." if bad else "."))
    _library_rescan()


def _library_rescan() -> str:
    """Ask Kavita to rescan its libraries. Returns '' on success, else the problem."""
    s = _library_settings()
    url, key = s.get("kavita_url", "").rstrip("/"), s.get("kavita_key", "")
    if not (url and key):
        return "No Kavita address / API key set."
    try:
        req = urllib.request.Request(url + "/api/Library/scan-all", method="POST", data=b"",
                                     headers={"x-api-key": key, "User-Agent": APP_NAME})
        with urllib.request.urlopen(req, timeout=15) as r:
            return "" if r.status < 300 else f"Kavita answered {r.status}."
    except Exception as exc:
        log.warning("Kavita rescan failed: %s", exc)
        return str(exc)


# ── Organise & tag the comics folder: full tags from the source site, artist sub-folders ──
ORGANISE_STATE = os.path.join(CONFIG_ROOT, "organise_state.json")
ORGANISE_MARK = "Tagged by Simple Site Rip"
ORGANISE_RETRY_DAYS = 30            # a gallery the site no longer has is retried after this long
ORGANISE_GAP_S = 2.0                # pause between site lookups (some sites rate-limit hard)
_ORG_LOCK = threading.Lock()
_ORG_JOB = {"running": False, "step": "", "done": 0, "total": 0, "tagged": 0, "moved": 0, "failed": 0, "last": ""}
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _comicinfo_read(archive: str) -> dict:
    """The fields of a .cbz's ComicInfo.xml (empty when it has none)."""
    import xml.etree.ElementTree as ET
    try:
        with zipfile.ZipFile(_long_path(archive)) as z:
            name = next((n for n in z.namelist() if n.lower() == "comicinfo.xml"), "")
            if not name:
                return {}
            root = ET.fromstring(z.read(name))
        return {el.tag: (el.text or "").strip() for el in root}
    except (OSError, zipfile.BadZipFile, ET.ParseError):
        return {}


def _comicinfo_replace(archive: str, xml: str) -> None:
    """Put a new ComicInfo.xml into a .cbz. When the old one is the last entry (how this app adds it), only the
    end of the file is rewritten; otherwise the archive is rebuilt next to itself and swapped in."""
    path = _long_path(archive)
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
    old = [i for i in infos if i.filename.lower() == "comicinfo.xml"]
    last = max(infos, key=lambda i: i.header_offset) if infos else None
    if len(old) == 1 and last is not None and old[0].header_offset == last.header_offset:
        with zipfile.ZipFile(path, "a") as z:   # drop the last entry, then append the new one in its place
            info = next(i for i in z.filelist if i.header_offset == last.header_offset)
            z.filelist.remove(info)
            del z.NameToInfo[info.filename]
            z.start_dir = info.header_offset
            z.fp.seek(z.start_dir)
            z._didModify = True
            z.writestr("ComicInfo.xml", xml)
        return
    tmp = path + ".ssr-tmp"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w") as dst:
        for i in src.infolist():
            if i.filename.lower() != "comicinfo.xml":
                dst.writestr(i, src.read(i), compress_type=i.compress_type)
        dst.writestr("ComicInfo.xml", xml)
    os.replace(tmp, path)


def _proper_case(name: str, stem: str) -> str:
    """'ohkami ryosuke' -> 'Ohkami Ryosuke': the spelling used in the file name, else title case."""
    i = stem.lower().find(name.lower())
    return stem[i:i + len(name)] if i >= 0 and name else name.title()


def _gallery_lookup(url: str) -> dict:
    """Gallery metadata from the site through gallery-dl (metadata only - nothing is downloaded)."""
    from gallery_dl import config as gconfig, extractor
    from gallery_dl.extractor.message import Message
    if not getattr(_gallery_lookup, "_loaded", False):
        gconfig.load([CONFIG_FILE])
        _gallery_lookup._loaded = True
    ex = extractor.find(url)
    if not ex:
        raise LookupError("no extractor for this site")
    for msg in ex:
        if msg[0] == Message.Directory:
            return dict(msg[-1])
    raise LookupError("the site returned no gallery")


def _source_url(archive: str, info: dict) -> str:
    """The gallery's page: ComicInfo's Web link, else built from the file name's leading ID and the site prefix of
    the page names ('site_123_001.jpg') with library.json "organise_sources": {"site": "https://…/{id}/"}."""
    if info.get("Web", "").startswith("http"):
        return info["Web"]
    m = re.match(r"(\d{1,10})\s", os.path.basename(archive))
    sources = _library_settings().get("organise_sources") or {}
    if not (m and sources):
        return ""
    try:
        with zipfile.ZipFile(_long_path(archive)) as z:
            first = next((n for n in z.namelist() if not n.lower().endswith(".xml")), "")
    except (OSError, zipfile.BadZipFile):
        return ""
    site = re.match(r"([A-Za-z0-9.-]+)_\d", os.path.basename(first))
    template = sources.get(site.group(1).lower(), "") if site else ""
    return template.replace("{id}", m.group(1)) if "{id}" in template else ""


def _organise_source(url: str) -> str:
    """The library.json "organise_sources" key whose site this URL is on ('' when it is not a gallery site)."""
    host = urllib.parse.urlsplit(url).netloc.lower()
    for key, template in (_library_settings().get("organise_sources") or {}).items():
        if host and urllib.parse.urlsplit(str(template)).netloc.lower() == host:
            return key
    return ""


def _comicinfo_from_fields(info: dict) -> str:
    """Write ComicInfo.xml from a dict of field -> text (empty fields are left out)."""
    from xml.sax.saxutils import escape
    body = "".join(f"  <{k}>{escape(v)}</{k}>\n" for k, v in info.items() if v)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n' + body + "</ComicInfo>\n")


def _artist_folder(info: dict) -> str:
    """Sub-folder name for a file in Organise & tag: its first writer (or group), made safe for Windows."""
    name = (info.get("Writer") or info.get("Teams") or "").split(",")[0].strip() or "_No artist"
    name = _BAD_NAME_CHARS.sub("_", name).strip(" .") or "_No artist"
    return name[:80]


def _organise_settings() -> dict:
    """Whether Organise & tag runs by itself, and whether it sorts files into artist folders."""
    s = _library_settings()
    return {"auto": s.get("organise_auto", True), "by_artist": s.get("organise_by_artist", True)}


def _organise_library(full: bool = False, reason: str = "") -> None:
    """Tag and sort the comics folder. Quick mode only looks at loose files in the top folder (new arrivals);
    full mode checks every file in every sub-folder."""
    root = _expand_root(_library_settings().get("comics_folder", ""))
    if not root or not os.path.isdir(root) or not _ORG_LOCK.acquire(blocking=False):
        return
    job = _ORG_JOB
    try:
        files = []
        if full:
            for dirpath, _dirs, names in os.walk(root):
                files += [os.path.join(dirpath, n) for n in names if n.lower().endswith((".cbz", ".zip"))]
        else:
            files = [os.path.join(root, n) for n in os.listdir(root) if n.lower().endswith((".cbz", ".zip"))
                     and os.path.isfile(os.path.join(root, n))]
        if not files:
            return
        files.sort()
        job.update(running=True, step="Starting…", done=0, total=len(files), tagged=0, moved=0, failed=0)
        try:
            state = json.loads(read_text(ORGANISE_STATE) or "{}")
        except ValueError:
            state = {}
        failed_at = state.setdefault("failed", {})
        by_artist = _organise_settings()["by_artist"]
        problems, last_lookup = [], 0.0
        for path in files:
            name = os.path.basename(path)
            job.update(step=name, done=job["done"] + 1)
            info = _comicinfo_read(path)
            url = _source_url(path, info)
            source = _organise_source(url) if url else ""
            if url and not source:   # e.g. a chapter of a series from another site: leave it where it is
                continue
            rating = str((_library_settings().get("organise_age_rating") or {}).get(source) or "")
            recent_fail = url and time.time() - failed_at.get(url, 0) < ORGANISE_RETRY_DAYS * 86400
            if ORGANISE_MARK not in info.get("Notes", "") and url and not recent_fail:
                time.sleep(max(0.0, ORGANISE_GAP_S - (time.time() - last_lookup)))
                last_lookup = time.time()
                try:
                    meta = _gallery_lookup(url)
                    stem = os.path.splitext(name)[0]
                    for key in ("artist", "group", "parody", "characters"):
                        meta[key] = [_proper_case(v, stem) for v in _as_list(meta.get(key))
                                     if v.lower() not in ("original", "various")]
                    raw = str(meta.get("title_en") or meta.get("title") or stem)
                    meta["title"] = _meta_from_filename(raw)["title"]
                    if meta.get("title_ja"):
                        meta["title_ja"] = _meta_from_filename(str(meta["title_ja"]))["title"]
                    pages = int(info.get("PageCount") or 0)
                    extra = f"  <AgeRating>{rating}</AgeRating>\n" if rating else ""
                    xml = _comicinfo_xml(meta, url, pages).replace(
                        "</ComicInfo>", f"{extra}  <Notes>{ORGANISE_MARK}</Notes>\n</ComicInfo>")
                    _comicinfo_replace(path, xml)
                    failed_at.pop(url, None)
                    job["tagged"] += 1
                    info = _comicinfo_read(path)
                except Exception as exc:   # gone from the site, rate limit, file in use…
                    if isinstance(exc, LookupError) or type(exc).__name__ == "NotFoundError":
                        failed_at[url] = time.time()   # only "the site doesn't have it" waits 30 days
                    job["failed"] += 1
                    problems.append(f"{name}: {str(exc)[:120]}")
                    log.warning("Organise: lookup/tag failed for %s: %s", name, exc)
            elif rating and info and info.get("AgeRating") != rating:   # tagged before age ratings existed
                try:
                    info["AgeRating"] = rating
                    info["Notes"] = info.pop("Notes", "")   # keep Notes last
                    _comicinfo_replace(path, _comicinfo_from_fields(info))
                    job["tagged"] += 1
                except (OSError, zipfile.BadZipFile) as exc:
                    problems.append(f"{name}: age rating not added ({exc})")
            if not info:   # no ComicInfo at all: build one from the file name so it can still be sorted
                try:
                    _put_comicinfo(path, _comicinfo_xml(_meta_from_filename(os.path.splitext(name)[0])))
                    info = _comicinfo_read(path)
                except (OSError, zipfile.BadZipFile):
                    pass
            if by_artist and info:
                dest_dir = os.path.join(root, _artist_folder(info))
                if os.path.normcase(os.path.dirname(path)) != os.path.normcase(dest_dir):
                    dest = os.path.join(dest_dir, name)
                    try:
                        if os.path.exists(_long_path(dest)):
                            raise OSError("a file with this name is already there")
                        os.makedirs(_long_path(dest_dir), exist_ok=True)
                        shutil.move(_long_path(path), _long_path(dest))
                        job["moved"] += 1
                    except OSError as exc:
                        problems.append(f"{name}: not moved ({exc})")
        if full:   # tidy up artist folders left empty
            for dirpath, dirs, names in os.walk(root, topdown=False):
                if dirpath != root and not dirs and not names:
                    try:
                        os.rmdir(dirpath)
                    except OSError:
                        pass
        state["last_full" if full else "last_quick"] = time.time()
        write_text(ORGANISE_STATE, json.dumps(state, indent=1))
        summary = (f"Checked {job['total']} file(s): tagged {job['tagged']}, moved {job['moved']} into artist folders"
                   + (f", {job['failed']} lookup(s) failed (retried in {ORGANISE_RETRY_DAYS} days)" if job["failed"] else "")
                   + ".")
        job["last"] = time.strftime("%d %b %H:%M") + " - " + summary
        if job["tagged"] or job["moved"] or problems or full:
            _add_message("warn" if problems else "ok", f"Library organised{' (' + reason + ')' if reason else ''}",
                         summary + (" Problems: " + "; ".join(problems[:8]) if problems else ""))
        if job["tagged"] or job["moved"] or full:
            _library_rescan()
    except Exception:
        log.warning("Organise run failed", exc_info=True)
        job["last"] = time.strftime("%d %b %H:%M") + " - stopped by an error (see the log)."
    finally:
        job.update(running=False, step="")
        _ORG_LOCK.release()


def _organise_auto_quick() -> None:
    """Every 10 minutes: tag and sort new loose files in the comics folder (if auto is on)."""
    if _organise_settings()["auto"]:
        _organise_library(full=False, reason="new files")


def _organise_auto_full() -> None:
    """Sundays 4 am: check every file in the comics folder (if auto is on)."""
    if _organise_settings()["auto"]:
        _organise_library(full=True, reason="weekly check")


@app.route("/api/library/organise/status")
def api_organise_status():
    """Progress of the current or last Organise & tag run (polled by the Library tab)."""
    return jsonify(dict(_ORG_JOB))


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


@app.route("/api/kavita/status")
def api_kavita_status():
    """Kavita status as JSON (see _kavita_state)."""
    return jsonify(_kavita_state())


# ── Start with Windows ───────────────────────────────────────────────────────
def _startup_file() -> str:
    """The real Startup folder (start.py points APPDATA into this folder, so build it from USERPROFILE)."""
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, "AppData", "Roaming", "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
                        f"{APP_NAME}.cmd")


def _set_autostart(on: bool) -> None:
    """Turn 'Start with Windows' on (write a small .cmd into the Startup folder) or off (delete it)."""
    path = _startup_file()
    if on:
        bat = os.path.join(APP_ROOT, f"Start {APP_NAME}.bat").replace("/", "\\")
        write_text(path, f'@echo off\r\nrem Starts {APP_NAME} minimised when you sign in. Untick it in {APP_NAME} '
                         f'(Config > Task Scheduler) to remove this file.\r\nset SSR_NO_BROWSER=1\r\n'
                         f'start "{APP_NAME}" /min "{bat}"\r\n')
    else:
        try:
            os.remove(path)
        except OSError:
            pass


# ── Keep the PC awake while downloading (Windows) ────────────────────────────
def _keep_awake() -> None:
    """Resets Windows' sleep timer while any task runs; does nothing when idle, so the PC can sleep normally."""
    if os.name == "nt" and _any_task_running():
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x00000001)  # ES_SYSTEM_REQUIRED (one-off reset)
        except Exception:
            pass


# ── Recycle bin for deleted tasks ────────────────────────────────────────────
TRASH_ROOT = os.path.join(os.path.dirname(TASKS_ROOT.rstrip("/\\")), "trash")
TRASH_KEEP_DAYS = 30


def _trash_task(slug: str) -> None:
    """Move a task folder to the recycle bin (kept for 30 days) instead of deleting it."""
    _unschedule_task(slug)
    os.makedirs(TRASH_ROOT, exist_ok=True)
    shutil.move(os.path.join(TASKS_ROOT, slug), os.path.join(TRASH_ROOT, f"{slug}__{dt.datetime.now():%Y%m%d-%H%M%S}"))


def _trash_list() -> list:
    """Deleted tasks waiting in the recycle bin, newest first, with days left before they are purged."""
    out = []
    for d in sorted(os.listdir(TRASH_ROOT), reverse=True) if os.path.isdir(TRASH_ROOT) else []:
        slug, _, stamp = d.rpartition("__")
        try:
            when = dt.datetime.strptime(stamp, "%Y%m%d-%H%M%S")
        except ValueError:
            continue
        name = read_text(os.path.join(TRASH_ROOT, d, "name.txt")).strip() or slug
        out.append({"id": d, "name": name, "deleted": when.strftime("%d %b %Y %H:%M"),
                    "days_left": max(0, TRASH_KEEP_DAYS - (dt.datetime.now() - when).days)})
    return out


def _purge_thumbs() -> None:
    """Delete saved cover pictures older than THUMBS_KEEP_DAYS."""
    cutoff = time.time() - THUMBS_KEEP_DAYS * 86400
    for n in os.listdir(THUMBS_DIR) if os.path.isdir(THUMBS_DIR) else []:
        try:
            if os.path.getmtime(os.path.join(THUMBS_DIR, n)) < cutoff:
                os.remove(os.path.join(THUMBS_DIR, n))
        except OSError:
            pass


def _purge_trash() -> None:
    """Every 6 hours: delete old covers and recycle-bin tasks past their 30 days."""
    _purge_thumbs()
    for t in _trash_list():
        if t["days_left"] <= 0:
            shutil.rmtree(os.path.join(TRASH_ROOT, t["id"]), ignore_errors=True)


# ── Duplicate URLs across tasks ──────────────────────────────────────────────
def _duplicate_note(urls, exclude) -> str:
    """'3 of these URLs are already in: my-task (2), other-task (1)' - or '' when none are."""
    want = {u.strip().rstrip("/") for u in urls if u.strip() and not u.strip().startswith("#")}
    if not want or not os.path.isdir(TASKS_ROOT):
        return ""
    hits, total = [], set()
    for slug in sorted(os.listdir(TASKS_ROOT)):
        if slug in exclude:
            continue
        have = {l.strip().rstrip("/") for l in read_text(os.path.join(TASKS_ROOT, slug, "urls.txt")).splitlines()}
        both = want & have
        if both:
            total |= both
            hits.append(f"{read_text(os.path.join(TASKS_ROOT, slug, 'name.txt')).strip() or slug} ({len(both)})")
    if not total:
        return ""
    more = f" and {len(hits) - 5} more" if len(hits) > 5 else ""
    return f"{len(total)} of these URLs are already in other tasks: {', '.join(hits[:5])}{more}."


# ============================================================================
# ── Task helpers: download folder, progress, failed URLs, partial cleanup ────
_PROGRESS_RE = re.compile(r'^\[(\d+)/(\d+)\] (\S+)', re.M)
_PATH_LINE_RE = re.compile(r'^(?:# )?([A-Za-z]:[\\/].+|/[^ ].+)$')
_FAIL_RE = re.compile(r'\[error\]|Traceback \(most recent|Failed to download', re.I)
_LOG_PARSE_CACHE: dict = {}
LOW_DISK_FILE = os.path.join(CONFIG_ROOT, "low_disk_gb.txt")
NOTIFY_FILE = os.path.join(CONFIG_ROOT, "notify.json")


def _split_cmd(command: str) -> list:
    """Split a command line like a shell would; falls back to plain spaces when the quotes don't match."""
    try:
        return shlex.split(command or "")
    except ValueError:
        return (command or "").split()


def _flag_value(parts: list, names: tuple) -> Optional[str]:
    """Value of a command-line flag, e.g. --destination X or --destination=X."""
    for i, p in enumerate(parts):
        if p in names and i + 1 < len(parts):
            return parts[i + 1]
        for n in names:
            if n.startswith("--") and p.startswith(n + "="):
                return p.split("=", 1)[1]
    return None


def _strip_flag(parts: list, names: tuple) -> list:
    """Remove a flag and its value from a command."""
    out, skip = [], False
    for p in parts:
        if skip:
            skip = False
            continue
        if p in names:
            skip = True
            continue
        if any(n.startswith("--") and p.startswith(n + "=") for n in names):
            continue
        out.append(p)
    return out


def _task_destination(command: str) -> str:
    """Download folder a task's command writes to (its -d/--destination, else the default folder)."""
    return _expand_root(_flag_value(_split_cmd(command), ("-d", "--destination")) or DOWNLOADS_ROOT)


def _long_path(p: str) -> str:
    """Windows long-path form, so galleries with very long names can be removed."""
    p = os.path.abspath(p)
    if os.name == "nt" and not p.startswith("\\\\?\\"):
        return "\\\\?\\" + p
    return p


def _fmt_duration(seconds: float) -> str:
    """Short human duration: '45s', '12m' or '2h 5m'."""
    seconds = int(seconds or 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h {seconds % 3600 // 60}m"


def _read_last_run(task_folder: str, tail_bytes: Optional[int] = None) -> str:
    """Text of the latest '==== Run at' section of logs.txt, ANSI colours removed."""
    path = os.path.join(task_folder, "logs.txt")
    try:
        with open(path, "rb") as f:
            if tail_bytes:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - tail_bytes))
            data = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    i = data.rfind("==== Run at")
    return _ANSI_RE.sub("", data[i:] if i >= 0 else data)


def _log_key(task_folder: str):
    """(modified time, size) of a task's logs.txt, used to tell when cached log parsing is stale."""
    try:
        st = os.stat(os.path.join(task_folder, "logs.txt"))
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _task_progress(task_folder: str) -> Optional[dict]:
    """{'done': 148, 'total': 294, 'url': ...} from gallery-dl's '[n/N] URL' lines."""
    key = _log_key(task_folder)
    cached = _LOG_PARSE_CACHE.get(("p", task_folder))
    if cached and cached[0] == key:
        return cached[1]
    text = _read_last_run(task_folder, tail_bytes=256 * 1024)
    last = None
    for m in _PROGRESS_RE.finditer(text):
        last = m
    res = {"done": int(last.group(1)), "total": int(last.group(2)), "url": last.group(3)} if last else None
    _LOG_PARSE_CACHE[("p", task_folder)] = (key, res)
    return res


def _failed_urls(task_folder: str) -> list:
    """Input URLs whose part of the latest run logged an error."""
    key = _log_key(task_folder)
    cached = _LOG_PARSE_CACHE.get(("f", task_folder))
    if cached and cached[0] == key:
        return cached[1]
    text = _read_last_run(task_folder)
    marks = list(_PROGRESS_RE.finditer(text))
    failed = []
    if marks:
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            if _FAIL_RE.search(text, m.end(), end) and m.group(3) not in failed:
                failed.append(m.group(3))
    elif _FAIL_RE.search(text):
        urls_txt = read_text(os.path.join(task_folder, "urls.txt")) or ""
        failed = [u.strip() for u in urls_txt.splitlines() if u.strip() and not u.strip().startswith("#")]
    _LOG_PARSE_CACHE[("f", task_folder)] = (key, failed)
    return failed


def _archive_path(task_folder: str, parts: list) -> Optional[str]:
    """Full path of the --download-archive database in a command, or None when it has none."""
    a = _flag_value(parts, ("--download-archive",))
    if not a:
        return None
    return a if os.path.isabs(a) else os.path.join(task_folder, a)


def _cleanup_partial(task_folder: str, parts: list) -> Optional[str]:
    """After a Stop, remove the gallery that was half-downloaded in ZIP/CBZ mode.

    gallery-dl only finishes a .zip/.cbz when the whole gallery is done, so a
    stopped one is unreadable, and the next run can't add to it. With
    "archive-mode": "memory" (set in gallery-dl.conf) an unfinished gallery is
    never written to the archive, so the next run downloads it again. Entries
    written by older runs in "file" mode are removed here when they can be
    matched (folders named "<id> <title>").
    Plain-folder downloads need nothing: the next run fills in missing files.
    """
    ext = "cbz" if "--cbz" in parts else ("zip" if "--zip" in parts else None)
    if not ext:
        return None
    dest = os.path.normcase(os.path.abspath(_flag_value(parts, ("-d", "--destination")) or DOWNLOADS_ROOT))
    gallery_dir = None
    for line in reversed(_read_last_run(task_folder, tail_bytes=256 * 1024).splitlines()):
        m = _PATH_LINE_RE.match(line.strip())
        if m:
            gallery_dir = os.path.dirname(os.path.abspath(m.group(1).strip()))
            break
    if not gallery_dir or not os.path.isdir(_long_path(gallery_dir)):
        return None   # the last gallery was completed (its folder is already gone)
    try:
        g = os.path.normcase(gallery_dir)
        if g == dest or os.path.commonpath([g, dest]) != dest:
            return None   # never touch anything outside the download folder
    except ValueError:
        return None
    shutil.rmtree(_long_path(gallery_dir), ignore_errors=True)
    zpath = gallery_dir + "." + ext
    if os.path.exists(_long_path(zpath)):
        try:
            os.remove(_long_path(zpath))
        except OSError:
            app.logger.warning("Could not remove partial archive %s", zpath, exc_info=True)
    note = ""
    arch = _archive_path(task_folder, parts)
    gid = re.match(r"(\d+)", os.path.basename(gallery_dir))
    if arch and os.path.exists(arch):
        if gid:
            prefix = f"{os.path.basename(os.path.dirname(gallery_dir)).lower()}{gid.group(1)}_"
            con = sqlite3.connect(arch)
            try:
                n = con.execute("DELETE FROM archive WHERE entry >= ? AND entry < ?",
                                (prefix, prefix[:-1] + "`")).rowcount
                con.commit()
            finally:
                con.close()
            if n:
                note = f" and its {n} archive entries"
    msg = f"{APP_NAME}: removed the half-downloaded gallery '{os.path.basename(gallery_dir)}'{note}."
    with open(os.path.join(task_folder, "logs.txt"), "a", encoding="utf-8") as f:
        f.write("\n" + msg + "\n")
    return msg


# ── Low-disk guard ──────────────────────────────────────────────────────────
def _low_disk_gb() -> float:
    """The free-space limit in GB below which tasks stop (default 5; 0 turns the guard off)."""
    try:
        return max(0.0, float(read_text(LOW_DISK_FILE) or 5))
    except ValueError:
        return 5.0


def _free_gb(path: str) -> Optional[float]:
    """Free space in GB on the drive holding a path (walks up to the nearest folder that exists)."""
    p = os.path.abspath(path)
    while not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    try:
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return None


def _disk_too_low(task_folder: str) -> Optional[str]:
    """A short reason like 'only 3.2 GB free on E:' when a task's drive is under the limit, else None."""
    limit = _low_disk_gb()
    if limit <= 0:
        return None
    dest = _task_destination(read_text(os.path.join(task_folder, "command.txt")) or "")
    free = _free_gb(dest)
    if free is not None and free < limit:
        drive = os.path.splitdrive(os.path.abspath(dest))[0] or dest
        return f"only {free:.1f} GB free on {drive} (limit {limit:g} GB)"
    return None


def _any_task_running() -> bool:
    """True when any task has a lock file (running or queued)."""
    try:
        return any(os.path.exists(os.path.join(TASKS_ROOT, d, "lock")) for d in os.listdir(TASKS_ROOT))
    except OSError:
        return False


def _low_disk_guard() -> None:
    """Every minute: stop and pause any running task whose drive is nearly full."""
    if _low_disk_gb() <= 0 or not os.path.isdir(TASKS_ROOT):
        return
    stopped = []
    for slug in sorted(os.listdir(TASKS_ROOT)):
        tf = os.path.join(TASKS_ROOT, slug)
        if not os.path.exists(os.path.join(tf, "lock")):
            continue
        low = _disk_too_low(tf)
        if not low:
            continue
        Path(os.path.join(tf, "paused")).touch()
        ok, _ = _stop_task(slug, reason=f"low disk space - {low}")
        if ok:
            stopped.append(read_text(os.path.join(tf, "name.txt")) or slug)
            app.logger.warning("Low disk: stopped and paused %s (%s)", slug, low)
    if stopped:
        _invalidate_task_cache()
        _notify("lowdisk", f"{APP_NAME}: disk nearly full",
                f"Stopped and paused {len(stopped)} task(s): {', '.join(stopped[:10])}. Free up space, then unpause them.")


# ── Notifications (ntfy / Discord) ────────────────────────────────────────────
_NOTIFY_DEFAULTS = {"ntfy": "", "discord": "", "on_finish": True, "on_fail": True,
                    "on_lowdisk": True, "on_all_done": True}


def _notify_settings() -> dict:
    """Phone notification settings (ntfy / Discord addresses and which events) merged over the defaults."""
    s = dict(_NOTIFY_DEFAULTS)
    try:
        s.update(json.loads(read_text(NOTIFY_FILE) or "{}"))
    except ValueError:
        pass
    return s


def _send_notification(title: str, message: str, tag: str = "information_source",
                       settings: Optional[dict] = None) -> list:
    """Send one notification to ntfy and/or Discord. Returns a list of error texts (empty = sent)."""
    s = settings or _notify_settings()
    errors = []
    if s.get("ntfy"):
        try:
            req = urllib.request.Request(
                s["ntfy"], data=message.encode("utf-8"), method="POST",
                headers={"Title": title.encode("ascii", "ignore").decode(), "Tags": tag})
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as exc:
            errors.append(f"ntfy: {exc}")
    if s.get("discord"):
        try:
            body = json.dumps({"content": f"**{title}**\n{message}"[:1900]}).encode("utf-8")
            req = urllib.request.Request(s["discord"], data=body, method="POST",
                                         headers={"Content-Type": "application/json", "User-Agent": "SimpleSiteRip"})
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as exc:
            errors.append(f"Discord: {exc}")
    return errors


def _notify(event: str, title: str, message: str, slug: str = "") -> None:
    """Record an event in the message bell and, if switched on for it, send a phone notification
    in the background. event: finish | fail | lowdisk | all_done.
    """
    level = {"finish": "ok", "fail": "error", "lowdisk": "warn", "all_done": "ok"}.get(event, "info")
    _add_message(level, title, message, slug)
    s = _notify_settings()
    if not (s.get("ntfy") or s.get("discord")) or not s.get("on_" + event):
        return
    tag = {"finish": "white_check_mark", "fail": "x", "lowdisk": "warning", "all_done": "tada"}.get(event, "bell")
    threading.Thread(target=_send_notification, args=(title, message, tag, s), daemon=True).start()


# ── Messages (bell + warning bar) ────────────────────────────────────────────
_MESSAGES_LOCK = threading.Lock()
_MESSAGES_MAX = 500
_MESSAGES_KEEP_ARCHIVED_DAYS = 30


def _messages_path() -> str:
    """Where the message bell's items are stored."""
    return os.path.join(CONFIG_ROOT, "messages.json")


def _load_messages() -> list:
    """All bell messages, oldest first ([] when the file is missing or damaged)."""
    try:
        return json.loads(read_text(_messages_path()) or "[]")
    except ValueError:
        return []


def _add_message(level: str, title: str, text: str, slug: str = "") -> None:
    """level: ok | info | warn | error. warn/error also show in the warning bar until archived."""
    now = dt.datetime.now()
    cutoff = (now - dt.timedelta(days=_MESSAGES_KEEP_ARCHIVED_DAYS)).isoformat(timespec="seconds")
    with _MESSAGES_LOCK:
        items = [m for m in _load_messages() if not (m.get("archived") and m.get("time", "") < cutoff)]
        items.append({"id": secrets.token_hex(6), "time": now.isoformat(timespec="seconds"), "level": level,
                      "title": title, "text": text, "slug": slug, "archived": False})
        write_text(_messages_path(), json.dumps(items[-_MESSAGES_MAX:], indent=1))


@app.route("/api/messages")
def api_messages():
    """Bell messages, newest first, plus the unread count."""
    items = _load_messages()
    return jsonify({"items": items[::-1], "unread": sum(1 for m in items if not m.get("archived"))})


@app.route("/api/messages/archive", methods=["POST"])
def api_messages_archive():
    """Body: {"ids": [...]} or {"all": true}."""
    body = request.get_json(silent=True) or {}
    ids = set(body.get("ids") or [])
    with _MESSAGES_LOCK:
        items = _load_messages()
        for m in items:
            if body.get("all") or m.get("id") in ids:
                m["archived"] = True
        write_text(_messages_path(), json.dumps(items, indent=1))
    return jsonify({"unread": sum(1 for m in items if not m.get("archived"))})


# ── Start / stop (shared by single, bulk, retry and the low-disk guard) ─────
def _start_task(slug: str, input_file: Optional[str] = None) -> tuple:
    """Start a task in the background. Returns (ok, message).
    Refuses when the task is paused, its drive is nearly full, or it is already running. The lock file is
    created atomically here, so two clicks can never start the same task twice.
    """
    task_folder = os.path.join(TASKS_ROOT, slug)
    if not os.path.isdir(task_folder):
        return False, "Task not found."
    if os.path.exists(os.path.join(task_folder, "paused")):
        return False, "Task is paused. Unpause it before running."
    low = _disk_too_low(task_folder)
    if low:
        return False, f"Not started: {low}. Free up space or lower the limit in Config > Task Scheduler."
    ensure_data_dirs(ensure_downloads=True)
    lock_path = os.path.join(task_folder, "lock")
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except FileExistsError:
        return False, "Task is already running."
    for stale in ("stopped", "stop_reason.txt"):
        try:
            os.remove(os.path.join(task_folder, stale))
        except OSError:
            pass
    _invalidate_task_cache()
    threading.Thread(target=run_task_background, args=(task_folder, input_file), daemon=True).start()
    return True, "Task started."


def _stop_task(slug: str, reason: Optional[str] = None) -> tuple:
    """Stop a running task (kills gallery-dl and its child processes) or take a queued one out of the queue.
    reason is shown in the log instead of 'stopped by you'. Returns (ok, message).
    """
    task_folder = os.path.join(TASKS_ROOT, slug)
    pid_text = (read_text(os.path.join(task_folder, "pid")) or "").strip()
    if reason:
        write_text(os.path.join(task_folder, "stop_reason.txt"), reason)
    if not pid_text:
        if os.path.exists(os.path.join(task_folder, "lock")):
            Path(os.path.join(task_folder, "stopped")).touch()   # still queued: it won't start
            _invalidate_task_cache()
            return True, "Removed from the queue."
        return False, "Task does not appear to be running."
    try:
        Path(os.path.join(task_folder, "stopped")).touch()
        if os.name == "nt":   # end gallery-dl.exe and the python.exe it launched
            subprocess.run(["taskkill", "/PID", pid_text, "/T", "/F"], capture_output=True,
                           creationflags=0x08000000)
        else:
            os.kill(int(pid_text), signal.SIGTERM)
    except ProcessLookupError:
        return False, "Process already finished."
    except ValueError:
        return False, "Invalid PID file."
    except Exception as exc:
        return False, f"Failed to stop task: {exc}"
    _invalidate_task_cache()
    return True, "Stop signal sent."


# ── Run tracking: per-gallery timeline (Details tab) and run reports (Stats tab) ──
RUNS_KEEP = 20
LOG_TAIL_LINES = 500
_EVENT_RE = re.compile(r'\[error\]|\[warning\]|429 Too Many|Waiting for|Simple Site Rip:', re.I)
_RUN_CACHE: dict = {}


def _pump_output(stream, logf, events_path: str) -> None:
    """Copy gallery-dl's output into logs.txt and note the time each URL/file/error appeared."""
    with open(events_path, "w", encoding="utf-8") as ev:
        ev.write(json.dumps({"t": round(time.time(), 2), "l": "__start__"}) + "\n")
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            logf.write(line + "\n")
            logf.flush()
            clean = _ANSI_RE.sub("", line).strip()
            if clean and (_PROGRESS_RE.match(clean) or _PATH_LINE_RE.match(clean) or _EVENT_RE.search(clean)):
                ev.write(json.dumps({"t": round(time.time(), 2), "l": clean}) + "\n")
                ev.flush()


def _item_name(d: str) -> str:
    """Display name of a gallery folder. Short chapter folders like 'c001' get their series name added."""
    base = os.path.basename(d.rstrip("\\/"))
    if len(base) <= 8:   # chapter folders like "c001": chapter first, then the series
        return base + " · " + os.path.basename(os.path.dirname(d.rstrip("\\/")))
    return base


def _fsize(p: str) -> int:
    """File size in bytes, or -1 when it can't be read."""
    try:
        return os.path.getsize(_long_path(p))
    except OSError:
        return -1


def _parse_run(task_folder: str) -> Optional[dict]:
    """Turn the latest run (logs.txt + run_events.jsonl) into a per-gallery timeline."""
    logs_path = os.path.join(task_folder, "logs.txt")
    events_path = os.path.join(task_folder, "run_events.jsonl")
    running = os.path.exists(os.path.join(task_folder, "lock"))
    key = (_log_key(task_folder), _log_key_of(events_path), running)
    cached = _RUN_CACHE.get(task_folder)
    if cached and cached[0] == key:
        return cached[1]

    logs = _read_last_run(task_folder)
    m = re.search(r"==== Run at (\S+) ====", logs)
    if not m:
        _RUN_CACHE[task_folder] = (key, None)
        return None
    started = m.group(1)
    try:
        start_ts = dt.datetime.fromisoformat(started).timestamp()
    except ValueError:
        start_ts = None

    records, timed = None, False
    if os.path.exists(events_path) and start_ts:
        try:
            with open(events_path, encoding="utf-8") as f:
                ev = [json.loads(x) for x in f if x.strip()]
            if ev and abs(ev[0]["t"] - start_ts) < 600:
                records, timed = [(e["t"], e["l"]) for e in ev[1:]], True
        except (OSError, ValueError, KeyError):
            records = None
    if records is None:
        records = [(None, l.strip()) for l in logs.splitlines()]

    cm = re.search(r"^\$ (.*)$", logs, re.M)
    raw_cmd = cm.group(1) if cm else (read_text(os.path.join(task_folder, "command.txt")) or "")
    used = _split_cmd(raw_cmd.replace("\\", "/"))   # keep Windows paths readable
    ext = "cbz" if "--cbz" in used else ("zip" if "--zip" in used else None)
    input_file = _flag_value(used, ("-i", "--input-file")) or ""
    has_markers = any(_PROGRESS_RE.match(l) for _, l in records)
    single_url = ""
    if not has_markers:
        urls = [u.strip() for u in (read_text(os.path.join(task_folder, input_file or "urls.txt")) or "").splitlines()
                if u.strip() and not u.strip().startswith("#")]
        single_url = urls[0] if len(urls) == 1 else ""

    items, cur, total, run_errors = [], None, 0, []

    def new_item(n, url, t):
        """Start a new gallery entry in the timeline being built."""
        it = {"n": n, "url": url, "t0": t, "tl": t, "dirs": [], "files": [], "skipped": 0,
              "errors": [], "waits": 0}
        items.append(it)
        return it

    for t, line in records:
        pm = _PROGRESS_RE.match(line)
        if pm:
            total = int(pm.group(2))
            cur = new_item(int(pm.group(1)), pm.group(3), t)
            continue
        fm = _PATH_LINE_RE.match(line)
        if fm:
            path = fm.group(1).strip()
            d = os.path.dirname(path)
            if cur is None or (not has_markers and cur["dirs"] and d != cur["dirs"][-1]):
                cur = new_item(len(items) + 1, single_url, t)
            if d not in cur["dirs"]:
                cur["dirs"].append(d)
            if line.startswith("# "):
                cur["skipped"] += 1
            else:
                cur["files"].append(path)
            if t:
                cur["tl"] = t
            continue
        low = line.lower()
        if "[error]" in low:
            msg = re.sub(r"^\[[^\]]+\]\[error\]\s*", "", line)
            (cur["errors"] if cur is not None else run_errors).append(msg)
        elif cur is not None and ("429" in line or "waiting for" in low):
            cur["waits"] += 1

    tail = logs[-4000:]
    if "Task finished successfully" in tail:
        result = "success"
    elif "Task stopped" in tail:
        result = "stopped"
    elif "Task timed out" in tail or "Task exited with code" in tail or "ERROR while running task" in tail:
        result = "failed"
    elif "removed from the queue" in tail:
        result = "stopped"
    else:
        result = "running" if running else "unknown"
    ended_at = None
    if result != "running":
        try:
            ended_at = os.path.getmtime(logs_path)
        except OSError:
            pass
    now = time.time()
    cleanup = re.findall(r"Simple Site Rip: removed the half-downloaded gallery '([^']+)'", logs)

    out_items, totals = [], {"files": 0, "skipped": 0, "errors": len(run_errors), "waits": 0, "bytes": 0}
    counts = {"done": 0, "failed": 0, "skipped": 0, "empty": 0, "running": 0, "stopped": 0}
    for i, it in enumerate(items):
        last = i == len(items) - 1
        if it["errors"]:
            status = "failed"
        elif last and result == "running":
            status = "running"
        elif last and result == "stopped":
            status = "stopped"
        elif not it["files"] and it["skipped"]:
            status = "skipped"
        elif not it["files"]:
            status = "empty"
        else:
            status = "done"
        nxt = items[i + 1]["t0"] if i + 1 < len(items) else None
        t1 = nxt or (now if status == "running" else (ended_at or it["tl"]))
        duration = round(t1 - it["t0"], 1) if (timed and it["t0"] and t1) else None
        d0 = it["dirs"][0] if it["dirs"] else ""
        pack = None
        size = 0
        if ext and d0:
            p = d0 + "." + ext
            ps = _fsize(p)
            pack = {"name": os.path.basename(p), "size": ps if ps >= 0 else None, "exists": ps >= 0}
            if ps > 0:
                size = ps
        if not size:
            for f in it["files"][:3000]:
                s = _fsize(f)
                if s > 0:
                    size += s
        counts[status] = counts.get(status, 0) + 1
        totals["files"] += len(it["files"])
        totals["skipped"] += it["skipped"]
        totals["errors"] += len(it["errors"])
        totals["waits"] += it["waits"]
        totals["bytes"] += size
        out_items.append({
            "i": i, "n": it["n"], "url": it["url"],
            "site": (urllib.parse.urlsplit(it["url"]).hostname or "").replace("www.", "") if it["url"] else "",
            "name": _item_name(d0) if d0 else (it["url"] or f"item {i + 1}"),
            "folder": d0, "status": status, "files": len(it["files"]), "skipped": it["skipped"],
            "errors": len(it["errors"]), "waits": it["waits"],
            "start": it["t0"], "end": t1 if timed else None, "duration": duration,
            "size": size, "pack": pack, "cleaned": bool(d0 and os.path.basename(d0) in cleanup),
            "_files": it["files"], "_errors": it["errors"],
        })
    total = total or len(items)
    run = {
        "started": started, "started_ts": start_ts, "ended_ts": ended_at, "running": result == "running",
        "result": result, "timed": timed, "mode": ext, "input": input_file,
        "source": (read_text(os.path.join(task_folder, "urls_source.txt")) or "").strip(),
        "destination": _expand_root(_flag_value(used, ("-d", "--destination")) or DOWNLOADS_ROOT),
        "command": raw_cmd, "total": total, "seen": len(items),
        "pending": max(0, total - len(items)), "counts": counts, "totals": totals,
        "run_errors": run_errors[:20], "items": out_items,
        "duration": round((ended_at or now) - start_ts, 1) if start_ts else None,
    }
    _RUN_CACHE[task_folder] = (key, run)
    return run


def _log_key_of(path: str):
    """(modified time, size) of any file, or None; a cheap 'has it changed?' key."""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _compact_run(run: Optional[dict]) -> Optional[dict]:
    """Copy of a parsed run without the internal '_' fields, ready to save or send as JSON."""
    if not run:
        return None
    out = dict(run)
    out["items"] = [{k: v for k, v in it.items() if not k.startswith("_")} for it in run["items"]]
    return out


def _save_run_report(task_folder: str, extra: dict) -> None:
    """Keep a report of each finished run for the Stats tab (newest RUNS_KEEP)."""
    _RUN_CACHE.pop(task_folder, None)
    run = _compact_run(_parse_run(task_folder))
    if not run:
        return
    run.update(extra)
    runs_dir = os.path.join(task_folder, "runs")
    os.makedirs(runs_dir, exist_ok=True)
    stamp = (run.get("started") or dt.datetime.now().isoformat()).replace(":", "").replace("-", "")[:15]
    with open(os.path.join(runs_dir, f"run-{stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(run, f)
    reports = sorted(n for n in os.listdir(runs_dir) if n.startswith("run-") and n.endswith(".json"))
    for old in reports[:-RUNS_KEEP]:
        try:
            os.remove(os.path.join(runs_dir, old))
        except OSError:
            pass


# ── Debug log per run + troubleshooting bundle (Details > Tools > Download Logs) ──
DEBUG_LOGS_KEEP = 3
_SECRET_KEY_RE = re.compile(r'("(?:[^"\\]*(?:password|passwd|token|secret|api[-_]?key|cookie|session|refresh|access)[^"\\]*)"\s*:\s*)"([^"]+)"', re.I)
_COOKIES_OBJ_RE = re.compile(r'("cookies"\s*:\s*)\{[^{}]*\}', re.I)


def _debug_overlay(task_folder: str) -> str:
    """A tiny extra gallery-dl config that writes a timestamped DEBUG log for this run."""
    path = os.path.join(task_folder, "debug-log.conf")
    overlay = {"output": {"logfile": {
        "path": os.path.join(task_folder, "debug.log").replace("\\", "/"),
        "level": "DEBUG", "mode": "w",
        "format": "{asctime} [{name}][{levelname}] {message}",
    }}}
    write_text(path, json.dumps(overlay, indent=2))
    return path


def _rotate_debug_log(task_folder: str) -> None:
    """Before a run: move the task's debug.log into its log archive and keep only the newest few."""
    src = os.path.join(task_folder, "debug.log")
    if not os.path.exists(src):
        return
    ddir = os.path.join(_archived_logs_dir(task_folder), "debug")
    os.makedirs(ddir, exist_ok=True)
    try:
        os.replace(src, os.path.join(ddir, dt.datetime.now().strftime("debug-%Y-%m-%dT%H%M%S.log")))
    except OSError:
        return
    old = sorted(n for n in os.listdir(ddir) if n.startswith("debug-"))
    for n in old[:-DEBUG_LOGS_KEEP]:
        try:
            os.remove(os.path.join(ddir, n))
        except OSError:
            pass


def _redact_config(text: str) -> str:
    """gallery-dl.conf with passwords, tokens, API keys and cookies blanked out."""
    text = _COOKIES_OBJ_RE.sub(r'\1"<removed>"', text)
    return _SECRET_KEY_RE.sub(r'\1"<removed>"', text)


def _cookie_summary(path: str) -> str:
    """Which sites a cookies.txt covers and when they expire - never the values."""
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return "none"
    doms, exp = {}, []
    for l in lines:
        if not l.strip() or (l.startswith("#") and not l.startswith("#HttpOnly_")):
            continue
        p = l.split("\t")
        if len(p) >= 7:
            d = p[0].replace("#HttpOnly_", "").lstrip(".")
            doms[d] = doms.get(d, 0) + 1
            try:
                if int(p[4]) > 0:
                    exp.append(int(p[4]))
            except ValueError:
                pass
    if not doms:
        return "file present but no cookies could be read (wrong format?)"
    s = ", ".join(f"{d} ({n})" for d, n in sorted(doms.items(), key=lambda x: -x[1]))
    if exp:
        first = min(exp)
        s += f" | first expiry {dt.datetime.fromtimestamp(first):%Y-%m-%d %H:%M}"
        if first < time.time():
            s += " (SOME COOKIES HAVE EXPIRED)"
    return s


def _troubleshooting_report(slug: str, task_folder: str) -> str:
    """Plain-text report for the troubleshooting bundle: versions, the task's settings, disk space,
    archive size, cookie status and recent errors. Logins and cookies are never included.
    """
    import platform
    import sys as _sys
    t = next((x for x in load_tasks() if x["slug"] == slug), {})
    cmd = read_text(os.path.join(task_folder, "command.txt")) or ""
    dest = _task_destination(cmd)
    free = _free_gb(dest)
    arch = _archive_path(task_folder, _split_cmd(cmd))
    n_arch = "-"
    if arch and os.path.exists(arch):
        try:
            con = sqlite3.connect(arch)
            n_arch = con.execute("SELECT COUNT(*) FROM archive").fetchone()[0]
            con.close()
        except Exception as exc:
            n_arch = f"unreadable ({exc})"
    W = []
    w = W.append
    w(f"{APP_NAME.upper()} TROUBLESHOOTING REPORT")
    w("=" * 72)
    w(f"Generated:        {dt.datetime.now():%Y-%m-%d %H:%M:%S}")
    w(f"System:           {platform.platform()} | Python {_sys.version.split()[0]}")
    w(f"gallery-dl:       {_get_tool_version('gallery-dl')}    yt-dlp: {_get_tool_version('yt-dlp')}")
    w(f"Config file:      {CONFIG_FILE}")
    w(f"Limits:           {_task_max_concurrent} tasks at once, low-disk stop below {_low_disk_gb():g} GB")
    w(f"Now:              {_tasks_running} running, {_tasks_queued} queued")
    w("")
    w("TASK")
    w("-" * 72)
    w(f"Name / folder:    {t.get('name', slug)}  ({task_folder})")
    w(f"Status:           {t.get('status', '?')}{'  (PAUSED)' if os.path.exists(os.path.join(task_folder, 'paused')) else ''}")
    w(f"Schedule:         {t.get('schedule') or 'manual'}   next: {t.get('next_run') or '-'}   timeout: {t.get('timeout') or '-'}")
    w(f"Command:          {cmd}")
    w(f"Download folder:  {dest}   ({'%.1f GB free' % free if free is not None else 'free space unknown'})")
    w(f"URL list:         {t.get('url_count', 0)} URLs, from {(read_text(os.path.join(task_folder, 'urls_source.txt')) or 'unknown').strip()}")
    w(f"Archive:          {arch or 'not used'}   entries: {n_arch}")
    w(f"Cookies:          {_cookie_summary(os.path.join(task_folder, 'cookies.txt')) if os.path.exists(os.path.join(task_folder, 'cookies.txt')) else 'none'}")
    w(f"OAuth site:       {t.get('oauth_site') or '-'}")
    le = (read_text(os.path.join(task_folder, "last_error.txt")) or "").strip()
    if le:
        w("")
        w("LAST ERROR")
        w("-" * 72)
        w(_ANSI_RE.sub("", le))
    run = _parse_run(task_folder)
    w("")
    w("LATEST RUN")
    w("-" * 72)
    if not run:
        w("No run in the current log.")
    else:
        c, tt = run["counts"], run["totals"]
        w(f"Started:          {run['started']}   result: {run['result']}   duration: {_fmt_duration(run['duration'] or 0)}")
        w(f"Mode:             {(run['mode'] or 'folder').upper()}   input file: {run['input'] or 'urls.txt'}")
        w(f"URLs:             {run['seen']} of {run['total']} processed; {c['done']} downloaded, {c['skipped']} already had, "
          f"{c['empty']} empty, {c['failed']} failed, {c['stopped']} stopped")
        w(f"Files:            {tt['files']} downloaded, {tt['skipped']} skipped, {tt['bytes'] / 1e6:.1f} MB, "
          f"{tt['waits']} rate-limit waits, {tt['errors']} error lines")
        for e in run["run_errors"]:
            w(f"Run error:        {e}")
        failed = [i for i in run["items"] if i["status"] == "failed"]
        if failed:
            w("")
            w(f"FAILED URLS ({len(failed)})")
            w("-" * 72)
            for i in failed:
                w(f"[{i['n']}] {i['url'] or i['name']}")
                w(f"     folder: {i['folder'] or '-'}   saved {i['files']} files before failing")
                for e in i["_errors"][:20]:
                    w(f"     ! {e}")
                if len(i["_errors"]) > 20:
                    w(f"     … {len(i['_errors']) - 20} more error lines (see logs/current-run.txt)")
    hist = (read_text(os.path.join(task_folder, "run_history.jsonl")) or "").strip().splitlines()
    if hist:
        w("")
        w("RUN HISTORY (latest 20)")
        w("-" * 72)
        for line in hist[-20:][::-1]:
            try:
                r = json.loads(line)
                res = "stopped" if r.get("stopped") else ("ok" if r.get("success") else "FAILED")
                w(f"{r.get('ts', '?')[:19]}  {res:8}  {_fmt_duration(r.get('duration', 0))}")
            except ValueError:
                pass
    w("")
    w("FILES IN THIS ZIP")
    w("-" * 72)
    w("report.txt              this summary")
    w("logs/current-run.txt    full log of the latest run (what the Logs tab shows)")
    w("logs/debug/*.log        DEBUG logs with timestamps: every request, retry and full error traceback")
    w("logs/archived/*.txt     logs of earlier runs")
    w("run/                    timestamped events, run history and saved run reports (JSON)")
    w("task/                   URL list(s), command, schedule - exactly what the task runs")
    w("config/                 gallery-dl.conf with passwords/tokens/cookies removed, custom site modules")
    w("Not included on purpose: cookies.txt and any login data.")
    return "\n".join(W) + "\n"


def _troubleshooting_zip(slug: str) -> io.BytesIO:
    """Build the troubleshooting .zip for a task in memory: the report plus current and archived logs."""
    tf = os.path.join(TASKS_ROOT, slug)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        def add(src, arc):
            """Add a file to the zip if it exists (unreadable files are skipped)."""
            if os.path.isfile(src):
                try:
                    z.write(src, arc)
                except OSError:
                    pass
        try:
            z.writestr("report.txt", _troubleshooting_report(slug, tf))
        except Exception as exc:
            z.writestr("report.txt", f"Report could not be built: {exc}\n")
        add(os.path.join(tf, "logs.txt"), "logs/current-run.txt")
        add(os.path.join(tf, "debug.log"), "logs/debug/current-run-debug.log")
        adir = _archived_logs_dir(tf)
        if os.path.isdir(adir):
            for n in sorted(os.listdir(adir)):
                add(os.path.join(adir, n), f"logs/archived/{n}")
            ddir = os.path.join(adir, "debug")
            if os.path.isdir(ddir):
                for n in sorted(os.listdir(ddir)):
                    add(os.path.join(ddir, n), f"logs/debug/{n}")
        for n in ("run_events.jsonl", "run_history.jsonl", "last_error.txt", "last_run.txt"):
            add(os.path.join(tf, n), f"run/{n}")
        rdir = os.path.join(tf, "runs")
        if os.path.isdir(rdir):
            for n in sorted(os.listdir(rdir)):
                add(os.path.join(rdir, n), f"run/reports/{n}")
        for n in ("urls.txt", "retry_urls.txt", "urls_source.txt", "command.txt", "cron.txt", "timeout.txt",
                  "oauth_site.txt", "name.txt", "debug-log.conf"):
            add(os.path.join(tf, n), f"task/{n}")
        try:
            z.writestr("config/gallery-dl.conf (secrets removed)", _redact_config(read_text(CONFIG_FILE) or ""))
        except Exception:
            pass
        exdirs = [os.path.join(CONFIG_ROOT, "extractors")]
        try:   # custom site modules wherever "module-sources" points
            ms = (json.loads(read_text(CONFIG_FILE) or "{}").get("extractor") or {}).get("module-sources") or []
            exdirs += [m if isinstance(m, str) else (m or {}).get("from", "") for m in ms if m]
        except (ValueError, AttributeError):
            pass
        seen = set()
        for exdir in exdirs:
            if exdir and os.path.isdir(exdir):
                for n in sorted(os.listdir(exdir)):
                    if n.endswith(".py") and n not in seen:
                        seen.add(n)
                        add(os.path.join(exdir, n), f"config/extractors/{n}")
    buf.seek(0)
    return buf


@app.route("/api/site-kinds")
def api_site_kinds():
    """Extra site domains for the Command-box recommendations, kept out of the page code."""
    try:
        return jsonify(json.loads(read_text(os.path.join(CONFIG_ROOT, "site_kinds.json")) or "{}"))
    except ValueError:
        return jsonify({})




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




@app.route("/tasks/bulk", methods=["POST"])
def tasks_bulk():
    """Run / stop / pause / unpause / delete several tasks at once."""
    ensure_data_dirs(ensure_downloads=False)
    action = request.form.get("action", "")
    slugs = [s for s in request.form.getlist("slugs")
             if is_valid_slug(s) and os.path.isdir(os.path.join(TASKS_ROOT, s))]
    labels = {"run": "Started", "stop": "Stopped", "pause": "Paused", "unpause": "Unpaused", "delete": "Deleted",
              "archive": "Archived", "unarchive": "Unarchived"}
    if action not in labels:
        flash("Unknown bulk action.", "error")
        return redirect(url_for("tasks"))
    if not slugs:
        flash("No tasks selected.", "info")
        return redirect(url_for("tasks"))
    done, problems = 0, []
    for s in slugs:
        tf = os.path.join(TASKS_ROOT, s)
        name = read_text(os.path.join(tf, "name.txt")) or s
        if action == "run":
            ok, msg = _start_task(s)
        elif action == "stop":
            ok, msg = _stop_task(s)
        elif action == "pause":
            Path(os.path.join(tf, "paused")).touch()
            ok, msg = True, ""
        elif action == "unpause":
            try:
                os.remove(os.path.join(tf, "paused"))
            except FileNotFoundError:
                pass
            ok, msg = True, ""
        elif action in ("archive", "unarchive"):
            _set_archived(s, action == "archive")
            ok, msg = True, ""
        else:  # delete
            if os.path.exists(os.path.join(tf, "lock")):
                ok, msg = False, "it is running — stop it first"
            else:
                try:
                    _trash_task(s)
                    ok, msg = True, ""
                except Exception as exc:
                    ok, msg = False, str(exc)
        if ok:
            done += 1
        else:
            problems.append(f"{name}: {msg}")
    _invalidate_task_cache()
    flash(f"{labels[action]} {done} of {len(slugs)} task(s).", "success" if done else "warning")
    for p in problems[:5]:
        flash(p, "warning")
    if len(problems) > 5:
        flash(f"…and {len(problems) - 5} more.", "warning")
    return redirect(url_for("tasks"))


@app.route("/tasks/<slug>/media/<path:subpath>")
def task_media(slug, subpath):
    """Serve a downloaded file from the task's own download folder (for Recent)."""
    if not is_valid_slug(slug):
        return "Invalid", 400
    root = _task_destination(read_text(os.path.join(TASKS_ROOT, slug, "command.txt")) or "")
    return send_from_directory(root, subpath)


@app.route("/tasks/<slug>/run")
def task_run(slug):
    """The latest run as a per-gallery timeline (Details tab)."""
    if not is_valid_slug(slug) or not os.path.isdir(os.path.join(TASKS_ROOT, slug)):
        return jsonify({"error": "Task not found"}), 404
    return jsonify({"run": _compact_run(_parse_run(os.path.join(TASKS_ROOT, slug)))})


@app.route("/tasks/<slug>/run/item/<int:i>")
def task_run_item(slug, i):
    """Full detail of one gallery of the latest run: every file saved, every error."""
    if not is_valid_slug(slug):
        return jsonify({"error": "Invalid task identifier"}), 400
    run = _parse_run(os.path.join(TASKS_ROOT, slug))
    if not run or not (0 <= i < len(run["items"])):
        return jsonify({"error": "Not found"}), 404
    it = dict(run["items"][i])
    files = it.pop("_files")
    it["file_names"] = [os.path.basename(f) for f in files[:2000]]
    it["more_files"] = max(0, len(files) - 2000)
    it["error_lines"] = it.pop("_errors")[:50]
    return jsonify({"item": it, "mode": run["mode"]})


@app.route("/tasks/<slug>/runs")
def task_runs(slug):
    """Saved run reports (Stats tab): summaries only."""
    if not is_valid_slug(slug):
        return jsonify({"error": "Invalid task identifier"}), 400
    runs_dir = os.path.join(TASKS_ROOT, slug, "runs")
    out = []
    if os.path.isdir(runs_dir):
        for n in sorted(os.listdir(runs_dir), reverse=True):
            if not (n.startswith("run-") and n.endswith(".json")):
                continue
            try:
                with open(os.path.join(runs_dir, n), encoding="utf-8") as f:
                    r = json.load(f)
            except (OSError, ValueError):
                continue
            r.pop("items", None)
            r["id"] = n[4:-5]
            out.append(r)
    return jsonify({"runs": out})


@app.route("/thumbs/<name>")
def thumb_file(name):
    """Serve a saved cover picture (only names in the expected hash format)."""
    if not re.fullmatch(r"[0-9a-f]{20}\.(jpg|jpeg|png|webp|gif|avif)", name):
        return Response("", status=404)
    return send_from_directory(THUMBS_DIR, name, max_age=86400)


@app.route("/today")
def today():
    """Everything downloaded today, across all tasks."""
    day = dt.date.today().isoformat()
    runs, tot, covers = [], {"runs": 0, "done": 0, "failed": 0, "files": 0, "bytes": 0}, []
    thumbs = {os.path.splitext(n)[0]: n for n in os.listdir(THUMBS_DIR)} if os.path.isdir(THUMBS_DIR) else {}
    for t in load_tasks():
        rdir = os.path.join(TASKS_ROOT, t["slug"], "runs")
        for fn in sorted(os.listdir(rdir)) if os.path.isdir(rdir) else []:
            if not fn.startswith(f"run-{day.replace('-', '')}"):
                continue
            try:
                r = json.loads(read_text(os.path.join(rdir, fn)) or "{}")
            except ValueError:
                continue
            c, tt = r.get("counts") or {}, r.get("totals") or {}
            row = {"slug": t["slug"], "name": t["name"], "started": (r.get("started") or "")[11:16], "result": r.get("result", ""),
                   "done": c.get("done", 0),
                   "_covers": [{"file": thumbs[_thumb_key(i["pack"]["name"])], "name": i.get("name") or "", "slug": t["slug"]}
                               for i in r.get("items") or [] if i.get("status") == "done" and (i.get("pack") or {}).get("name")
                               and _thumb_key(i["pack"]["name"]) in thumbs],
                   "failed": c.get("failed", 0) or (len(r.get("run_errors") or []) if r.get("result") in ("failed", "error") else 0),
                   "files": tt.get("files", 0),
                   "bytes": tt.get("bytes", 0), "duration": r.get("duration") or 0, "retry": r.get("retry")}
            runs.append(row)
            tot["runs"] += 1
            for k in ("done", "failed", "files", "bytes"):
                tot[k] += row[k] or 0
    runs.sort(key=lambda r: r["started"], reverse=True)
    covers = [c for r in runs for c in r.pop("_covers")][:60]
    running = [t for t in load_tasks() if t["status"] == "running"]
    return render_template("today.html", runs=runs, tot=tot, running=running, covers=covers, day=dt.date.today().strftime("%A %d %B %Y"))


@app.route("/tasks/<slug>/runs/<rid>")
def task_run_report(slug, rid):
    """One saved run report (Stats tab) as JSON."""
    if not is_valid_slug(slug) or not re.fullmatch(r"[0-9T.]+", rid):
        return jsonify({"error": "Invalid"}), 400
    p = os.path.join(TASKS_ROOT, slug, "runs", f"run-{rid}.json")
    if not os.path.exists(p):
        return jsonify({"error": "Not found"}), 404
    with open(p, encoding="utf-8") as f:
        return jsonify({"run": json.load(f)})




# ── Recent downloads (thumbnails) ───────────────────────────────────────────────
def _recent_files(log_path: str, root: str, limit: int = RECENT_ITEMS) -> list:
    """The newest downloaded pictures/videos named in a log, limited to files inside root
    (for the Recent tab). Each item has its path relative to root.
    """
    root_n = os.path.normcase(os.path.abspath(root))
    seen, out = set(), []
    for line in reversed(_tail_lines(log_path, 600)):
        m = _PATH_LINE_RE.match(_ANSI_RE.sub("", line).strip())
        if not m:
            continue
        full = os.path.abspath(m.group(1).strip())
        ext = os.path.splitext(full)[1].lower()
        if ext not in IMAGE_EXTS | VIDEO_EXTS or full in seen:
            continue
        seen.add(full)
        if not os.path.normcase(full).startswith(root_n + os.sep) or not os.path.isfile(full):
            continue
        rel = os.path.relpath(full, root).replace("\\", "/")
        out.append({"rel": rel, "filename": os.path.basename(full), "is_image": ext in IMAGE_EXTS, "is_video": ext in VIDEO_EXTS})
        if len(out) >= limit:
            break
    return out


# ── Pages ───────────────────────────────────────────────────────────────────────
@app.route("/")
def home():
    """The start page is the task list."""
    return redirect(url_for("tasks"))


@app.route("/healthz")
def healthz():
    """Small 'is it running?' answer for scripts and launchers (no password needed)."""
    return jsonify({"ok": True, "app": APP_NAME, "version": APP_VERSION})


@app.route("/tasks", methods=["GET", "POST"])
def tasks():
    """Task list page (GET); creating or saving a task (POST, see _save_task_form)."""
    ensure_data_dirs()
    if request.method == "POST":
        return _save_task_form()
    return render_template("tasks.html", tasks=load_tasks(), oauth_sites=OAUTH_SITES, downloads_root=DOWNLOADS_ROOT,
                           task_concurrent_max=_task_max_concurrent)


def _save_task_form():
    """Create a task (optionally split into several) or save edits to an existing one."""
    f = request.form
    editing = f.get("editing_flag") == "1"
    original = f.get("original_slug", "").strip()
    back = url_for("tasks", selected=original) if editing and original else url_for("tasks", panel="new")
    name = f.get("name", "").strip()
    if not name:
        flash("Task name is required.", "error")
        return redirect(back)
    keep_urls = f.get("keep_existing_urls") == "1"
    upload = request.files.get("urls_file")
    urls_text, source = f.get("urls", "").strip(), "typed into the form"
    if upload and upload.filename:
        raw = upload.read(10 * 1024 * 1024 + 1)
        if len(raw) > 10 * 1024 * 1024:
            flash("URL list too large (max 10 MB). Split it into several tasks.", "error")
            return redirect(back)
        urls_text, source, keep_urls = raw.decode("utf-8", errors="replace").strip(), upload.filename, False
    elif urls_text:
        keep_urls = False
        if len(urls_text.encode("utf-8")) > 10 * 1024 * 1024:
            flash("URL list too large (max 10 MB). Split it into several tasks.", "error")
            return redirect(back)
    if not keep_urls and not urls_text:
        flash("Add at least one URL (or upload a .txt list).", "error")
        return redirect(back)
    if editing and not original:
        flash("Missing task to edit.", "error")
        return redirect(url_for("tasks"))

    dest = f.get("destination", "").strip().strip('"').replace("\\", "/")
    if dest:
        if not os.path.isabs(_expand_root(dest)):
            flash("Download folder must be a full path, for example E:/Downloads", "error")
            return redirect(back)
        try:
            os.makedirs(_expand_root(dest), exist_ok=True)
        except OSError as exc:
            flash(f"Can't use download folder '{dest}': {exc}", "error")
            return redirect(back)

    move_to = f.get("move_to", "").strip().strip('"').replace("\\", "/")
    if move_to and not os.path.isabs(_expand_root(move_to)):
        flash("'When finished, move to' must be a full path, for example E:/Finished", "error")
        return redirect(back)

    schedule = f.get("schedule", "").strip() if f.get("schedule_mode", "cron" if f.get("schedule") else "manual") == "cron" else ""
    if schedule and not croniter.is_valid(schedule):
        flash(f"'{schedule}' is not a valid cron schedule - saved without a schedule.", "warning")
        schedule = ""
    oauth_site = f.get("oauth_site", "").strip()
    oauth_site = oauth_site if oauth_site in OAUTH_SITES else ""

    # Command: add --config / --destination when missing; a chosen folder replaces the destination.
    parts = _split_cmd(f.get("command", "").strip() or "gallery-dl --input-file urls.txt")
    if parts and os.path.basename(parts[0]).lower().startswith("gallery-dl"):
        if dest:
            parts = _strip_flag(parts, ("-d", "--destination"))
        extra = []
        if _flag_value(parts, ("-c", "--config")) is None:
            extra += ["--config", _to_portable(CONFIG_FILE)]
        if _flag_value(parts, ("-d", "--destination")) is None:
            extra += ["--destination", _to_portable(dest or DOWNLOADS_ROOT)]
        parts = parts[:1] + extra + parts[1:]
    command = " ".join(shlex.quote(x) for x in parts)

    cookies = request.files.get("cookies_file")
    cookies_raw = None
    if cookies and cookies.filename:
        cookies_raw = cookies.read(1024 * 1024 + 1)
        if len(cookies_raw) > 1024 * 1024:
            flash("Cookies file too large (max 1 MB).", "error")
            return redirect(back)
        first = cookies_raw[:512].decode("utf-8", "replace").lstrip().split("\n")[0].strip()
        if first and not first.startswith("#") and "\t" not in first:
            flash("That file doesn't look like a cookies.txt (Netscape format).", "error")
            return redirect(back)

    slug = slugify(name)
    if editing:
        if original != slug:
            if os.path.exists(os.path.join(TASKS_ROOT, slug)):
                flash(f"A task named '{name}' already exists.", "error")
                return redirect(back)
            if os.path.exists(os.path.join(TASKS_ROOT, original, "lock")):
                flash("Stop the task before renaming it.", "error")
                return redirect(back)
            _unschedule_task(original)
            os.rename(os.path.join(TASKS_ROOT, original), os.path.join(TASKS_ROOT, slug))
        jobs = [(slug, name, None if keep_urls else urls_text, source)]
    else:
        try:
            split_n = max(1, min(50, int(f.get("split_count") or 1)))
        except ValueError:
            split_n = 1
        lines = [l.strip() for l in urls_text.splitlines() if l.strip()]
        split_n = min(split_n, max(1, len(lines)))
        if split_n > 1:
            jobs = []
            for i in range(split_n):
                chunk = lines[i * len(lines) // split_n:(i + 1) * len(lines) // split_n]
                part_name = f"{name}-{i + 1:02d}"
                jobs.append((slugify(part_name), part_name, "\n".join(chunk), f"{source} (part {i + 1} of {split_n})"))
        else:
            jobs = [(slug, name, urls_text, source)]
        taken = [j[1] for j in jobs if os.path.exists(os.path.join(TASKS_ROOT, j[0]))]
        if taken:
            flash(f"A task named '{taken[0]}' already exists. Pick another name.", "error")
            return redirect(back)

    for jslug, jname, jurls, jsource in jobs:
        tf = os.path.join(TASKS_ROOT, jslug)
        os.makedirs(tf, exist_ok=True)
        write_text(os.path.join(tf, "name.txt"), jname)
        write_text(os.path.join(tf, "command.txt"), command)
        if jurls is not None:
            write_text(os.path.join(tf, "urls.txt"), jurls + "\n")
            write_text(os.path.join(tf, "urls_source.txt"), jsource)
        for fname, value in (("cron.txt", schedule), ("oauth_site.txt", oauth_site), ("move_to.txt", move_to)):
            if value:
                write_text(os.path.join(tf, fname), value)
            elif os.path.exists(os.path.join(tf, fname)):
                os.remove(os.path.join(tf, fname))
        if cookies_raw is not None:
            with open(os.path.join(tf, "cookies.txt"), "wb") as fh:
                fh.write(cookies_raw)
        if not os.path.exists(os.path.join(tf, "logs.txt")):
            write_text(os.path.join(tf, "logs.txt"), "")
        if schedule:
            _reschedule_task(jslug, schedule)
        else:
            _unschedule_task(jslug)
    if "--cookies" in command and not os.path.exists(os.path.join(TASKS_ROOT, jobs[0][0], "cookies.txt")):
        flash("The command uses --cookies but this task has no cookies.txt yet - upload one in Edit.", "warning")
    _invalidate_task_cache()
    dup = _duplicate_note([l for j in jobs if j[2] for l in j[2].splitlines()], {j[0] for j in jobs} | {original})
    if dup:
        flash(dup, "warning")
    if len(jobs) > 1:
        flash(f"Created {len(jobs)} tasks ({jobs[0][1]} … {jobs[-1][1]}).", "success")
    else:
        flash("Task saved." if editing else "Task created.", "success")
    return redirect(url_for("tasks", selected=jobs[0][0]))


@app.route("/tasks/<slug>/action", methods=["POST"])
def task_action(slug):
    """Buttons on a task: run, stop, retry_failed, pause, duplicate, delete (to the recycle bin),
    add_urls and clear_logs. Shows the result as a flash message.
    """
    tf = os.path.join(TASKS_ROOT, slug)
    if not is_valid_slug(slug) or not os.path.isdir(tf):
        flash("Task not found.", "error")
        return redirect(url_for("tasks"))
    action = request.form.get("action", "")
    here = url_for("tasks", selected=slug)
    if action == "run":
        ok, msg = _start_task(slug)
        flash("Task started." if ok else msg, "success" if ok else "error")
    elif action == "stop":
        ok, msg = _stop_task(slug)
        flash(msg, "success" if ok else "info")
    elif action == "retry_failed":
        failed = _failed_urls(tf)
        if not failed:
            flash("No failed URLs in the last run.", "info")
        else:
            write_text(os.path.join(tf, "retry_urls.txt"), "\n".join(failed) + "\n")
            ok, msg = _start_task(slug, input_file="retry_urls.txt")
            flash(f"Retrying {len(failed)} failed URL(s)." if ok else msg, "success" if ok else "error")
    elif action == "pause":
        paused = os.path.join(tf, "paused")
        if os.path.exists(paused):
            os.remove(paused)
            flash("Task unpaused.", "success")
        else:
            Path(paused).touch()
            flash("Task paused.", "success")
    elif action == "duplicate":
        base = (read_text(os.path.join(tf, "name.txt")).strip() or slug) + " copy"
        new_name, n = base, 2
        while os.path.exists(os.path.join(TASKS_ROOT, slugify(new_name))):
            new_name, n = f"{base} {n}", n + 1
        nf = os.path.join(TASKS_ROOT, slugify(new_name))
        os.makedirs(nf)
        for fname in ("urls.txt", "urls_source.txt", "command.txt", "cron.txt", "cookies.txt", "oauth_site.txt", "timeout.txt"):
            if os.path.exists(os.path.join(tf, fname)):
                shutil.copy2(os.path.join(tf, fname), os.path.join(nf, fname))
        write_text(os.path.join(nf, "name.txt"), new_name)
        write_text(os.path.join(nf, "logs.txt"), "")
        _invalidate_task_cache()
        flash(f"Duplicated as '{new_name}'.", "success")
        return redirect(url_for("tasks", selected=slugify(new_name)))
    elif action == "delete":
        if os.path.exists(os.path.join(tf, "lock")):
            flash("Stop the task before deleting it.", "error")
            return redirect(here)
        _trash_task(slug)
        _invalidate_task_cache()
        flash("Task moved to the recycle bin (Config > Backup & Restore, kept 30 days). Downloaded files were kept.", "success")
        return redirect(url_for("tasks"))
    elif action == "add_urls":
        new = [l.strip() for l in request.form.get("urls", "").splitlines() if l.strip()]
        path = os.path.join(tf, "urls.txt")
        have = {l.strip().rstrip("/") for l in read_text(path).splitlines()}
        add, seen = [], set()
        for u in new:
            key = u.rstrip("/")
            if key not in have and key not in seen:
                add.append(u)
                seen.add(key)
        if add:
            old = read_text(path)
            write_text(path, old + ("" if not old or old.endswith("\n") else "\n") + "\n".join(add) + "\n")
            _invalidate_task_cache()
        skipped = len(new) - len(add)
        flash(f"Added {len(add)} URL(s)." + (f" {skipped} were already in this task." if skipped else ""),
              "success" if add else "info")
        dup = _duplicate_note(add, {slug})
        if dup:
            flash(dup, "warning")
        return redirect(here)
    elif action in ("clear_logs", "delete_archive", "delete_cookies"):
        target = {"clear_logs": "logs.txt", "delete_archive": "archive.sqlite", "delete_cookies": "cookies.txt"}[action]
        path = os.path.join(tf, target)
        if action == "clear_logs":
            write_text(path, "")
        elif os.path.exists(path):
            os.remove(path)
        flash({"clear_logs": "Logs cleared.", "delete_archive": "Archive deleted - the next run downloads everything again.",
               "delete_cookies": "Cookies deleted."}[action], "success")
    else:
        flash("Unknown action.", "error")
    _invalidate_task_cache()
    return redirect(here)


# ── Task APIs ───────────────────────────────────────────────────────────────────
@app.route("/api/tasks")
def api_tasks():
    """All tasks as JSON for the live task list, with progress and failed-URL counts."""
    out = []
    for t in load_tasks():
        tf = os.path.join(TASKS_ROOT, t["slug"])
        item = {k: t.get(k) for k in ("id", "slug", "name", "schedule", "next_run", "status", "last_run", "has_archive",
                                      "has_cookies", "oauth_site", "oauth_authenticated", "destination", "archived")}
        try:
            item["progress"] = _task_progress(tf)
            item["failed"] = 0 if t["status"] == "running" else len(_failed_urls(tf))
        except Exception:
            item["progress"], item["failed"] = None, 0
        out.append(item)
    return jsonify(out)


def _set_archived(slug: str, on: bool) -> None:
    """Archived tasks are hidden from the task list's normal views and skip scheduled runs."""
    marker = os.path.join(TASKS_ROOT, slug, "archived")
    if on:
        Path(marker).touch()
    else:
        try:
            os.remove(marker)
        except FileNotFoundError:
            pass
    _invalidate_task_cache()


@app.route("/api/tasks/<slug>/archive", methods=["POST"])
def api_task_archive(slug):
    """Archive or unarchive one task. Body: {"archived": true|false}; without a body it toggles."""
    tf = os.path.join(TASKS_ROOT, slug)
    if not is_valid_slug(slug) or not os.path.isdir(tf):
        return jsonify({"error": "Task not found."}), 404
    want = (request.get_json(silent=True) or {}).get("archived")
    on = (not os.path.exists(os.path.join(tf, "archived"))) if want is None else bool(want)
    _set_archived(slug, on)
    return jsonify({"slug": slug, "archived": on})


@app.route("/api/queue")
def api_queue():
    """How many tasks are running and queued, and the limit."""
    return jsonify({"running": _tasks_running, "queued": _tasks_queued, "max_concurrent": _task_max_concurrent})


@app.route("/api/disk")
def api_disk():
    """Total, used and free bytes of the downloads drive."""
    try:
        u = shutil.disk_usage(DOWNLOADS_ROOT if os.path.exists(DOWNLOADS_ROOT) else _BASE)
        return jsonify({"total": u.total, "used": u.used, "free": u.free})
    except OSError:
        return jsonify({"error": "unavailable"}), 500


def _task_dir_or_404(slug):
    """Folder of a task, or None when the name is invalid or the task doesn't exist."""
    tf = os.path.join(TASKS_ROOT, slug)
    return tf if is_valid_slug(slug) and os.path.isdir(tf) else None


@app.route("/tasks/<slug>/logs")
def task_logs(slug):
    """A task's log as JSON (whole file, or the last ?tail= lines)."""
    tf = _task_dir_or_404(slug)
    if not tf:
        return jsonify({"error": "Task not found"}), 404
    path = os.path.join(tf, "logs.txt")
    tail = request.args.get("tail", type=int)
    content = "\n".join(_tail_lines(path, tail)) if tail else read_text(path)
    return jsonify({"slug": slug, "content": content if os.path.exists(path) else "No logs yet - the task has not run."})


@app.route("/tasks/<slug>/logs/stream")
def task_logs_stream(slug):
    """Live log for the Logs tab (Server-Sent Events): the last lines first, then each new chunk
    as gallery-dl writes it.
    """
    tf = _task_dir_or_404(slug)
    if not tf:
        return Response("", status=404)
    path = os.path.join(tf, "logs.txt")

    def events():
        """Yield the log's new text about once a second; start over when the log is rotated or cleared."""
        pos = -1
        while True:
            try:
                size = os.path.getsize(path) if os.path.exists(path) else 0
                if pos < 0 or size < pos:      # first message, or the log was rotated/cleared
                    yield "data: " + json.dumps({"reset": True, "content": "\n".join(_tail_lines(path, LOG_TAIL_LINES))}) + "\n\n"
                    pos = size
                elif size > pos:
                    with open(path, "rb") as fh:
                        fh.seek(pos)
                        chunk = fh.read().decode("utf-8", errors="replace")
                    pos = size
                    yield "data: " + json.dumps({"reset": False, "content": chunk}) + "\n\n"
                else:
                    yield ": keep-alive\n\n"
                time.sleep(1)
            except GeneratorExit:
                return
            except OSError:
                time.sleep(1)

    return Response(events(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/tasks/<slug>/logs/download")
def download_task_logs(slug):
    """Download the plain log (?plain=1) or the full troubleshooting .zip."""
    tf = _task_dir_or_404(slug)
    if not tf:
        return jsonify({"error": "Task not found"}), 404
    if request.args.get("plain") == "1":
        path = os.path.join(tf, "logs.txt")
        if not os.path.exists(path):
            return jsonify({"error": "No logs yet"}), 404
        return send_file(path, as_attachment=True, download_name=f"{slug}-logs.txt")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    return send_file(_troubleshooting_zip(slug), mimetype="application/zip", as_attachment=True,
                     download_name=f"{slug}-troubleshooting-{stamp}.zip")


@app.route("/tasks/<slug>/logs/archived")
def task_logs_archived(slug):
    """List a task's archived logs (name, time, size), newest first."""
    tf = _task_dir_or_404(slug)
    if not tf:
        return jsonify({"error": "Task not found"}), 404
    adir = _archived_logs_dir(tf)
    files = []
    for n in sorted(os.listdir(adir), reverse=True) if os.path.isdir(adir) else []:
        m = _ARCHIVED_LOG_RE.match(n)
        if m:
            files.append({"name": n, "ts": m.group(1), "size": os.path.getsize(os.path.join(adir, n))})
    return jsonify({"files": files})


@app.route("/tasks/<slug>/logs/archived/<name>")
def task_log_archived_file(slug, name):
    """Download one archived log (only names in the archive's own format)."""
    tf = _task_dir_or_404(slug)
    if not tf or not _ARCHIVED_LOG_RE.match(name):
        return "Not found", 404
    return send_from_directory(_archived_logs_dir(tf), name, as_attachment=True)


@app.route("/tasks/<slug>/urls")
def task_urls(slug):
    """A task's URL list as JSON."""
    tf = _task_dir_or_404(slug)
    if not tf:
        return jsonify({"error": "Task not found"}), 404
    return jsonify({"content": read_text(os.path.join(tf, "urls.txt"))})


@app.route("/tasks/<slug>/history")
def task_history(slug):
    """The task's last 50 runs from run_history.jsonl, newest first."""
    tf = _task_dir_or_404(slug)
    if not tf:
        return jsonify({"error": "Task not found"}), 404
    runs = []
    for line in read_text(os.path.join(tf, "run_history.jsonl")).splitlines():
        try:
            runs.append(json.loads(line))
        except ValueError:
            pass
    return jsonify({"runs": runs[::-1][:50]})


@app.route("/tasks/<slug>/recent")
def task_recent(slug):
    """The newest pictures/videos this task downloaded (Recent tab)."""
    tf = _task_dir_or_404(slug)
    if not tf:
        return jsonify({"error": "Task not found"}), 404
    root = _task_destination(read_text(os.path.join(tf, "command.txt")))
    items = _recent_files(os.path.join(tf, "logs.txt"), root)
    for it in items:
        it["url"] = url_for("task_media", slug=slug, subpath=it["rel"])
    return jsonify({"items": items})


# ── Quick download (one URL, no task) ───────────────────────────────────────────
QUICK_DIR = os.path.join(CONFIG_ROOT, "quick")
QUICK_LOG = os.path.join(QUICK_DIR, "log.txt")
_quick = {"proc": None}


def _quick_running() -> bool:
    """True while a Quick Download is still running."""
    return _quick["proc"] is not None and _quick["proc"].poll() is None


@app.route("/quick", methods=["GET", "POST"])
def quick_download():
    """Quick Download page: start gallery-dl for one URL without making a task (POST), or show the page."""
    if request.method == "POST":
        url = request.form.get("url", "").strip()
        if not re.match(r"^https?://", url):
            flash("Enter a full URL starting with http:// or https://", "error")
        elif _quick_running():
            flash("A quick download is already running - stop it or wait.", "warning")
        else:
            os.makedirs(QUICK_DIR, exist_ok=True)
            ensure_data_dirs(ensure_downloads=True)
            cmd = [sys.executable, "-m", "gallery_dl", "--config", CONFIG_FILE, "--destination", DOWNLOADS_ROOT, url]
            logf = open(QUICK_LOG, "a", encoding="utf-8")
            logf.write(f"\n==== {dt.datetime.now():%Y-%m-%d %H:%M:%S} {url} ====\n")
            logf.flush()
            _quick["proc"] = subprocess.Popen(cmd, cwd=QUICK_DIR, stdout=logf, stderr=subprocess.STDOUT,
                                              env=dict(os.environ, PYTHONUNBUFFERED="1"), creationflags=CREATE_NO_WINDOW)
            flash("Download started.", "success")
        return redirect(url_for("quick_download"))
    prefill = request.args.get("url", "")
    return render_template("quick.html", running=_quick_running(), config_path=CONFIG_FILE, download_root=DOWNLOADS_ROOT,
                           prefill=prefill if re.match(r"^https?://", prefill) else "", base_url=request.host_url.rstrip("/"),
                           tasks=[t for t in load_tasks() if not t.get("archived")])


@app.route("/one-time")
def one_time_redirect():
    """Old address of the Quick Download page."""
    return redirect(url_for("quick_download"))


@app.route("/quick/log")
def quick_log():
    """The Quick Download log (last lines) and whether it is still running."""
    return jsonify({"content": "\n".join(_tail_lines(QUICK_LOG, LOG_TAIL_LINES)), "running": _quick_running()})


@app.route("/quick/log/download")
def quick_log_download():
    """Download the whole Quick Download log."""
    if not os.path.exists(QUICK_LOG):
        return "No log yet", 404
    return send_file(QUICK_LOG, as_attachment=True, download_name="quick-download-log.txt")


@app.route("/quick/clear", methods=["POST"])
def quick_clear():
    """Empty the Quick Download log."""
    write_text(QUICK_LOG, "")
    flash("Log cleared.", "success")
    return redirect(url_for("quick_download"))


@app.route("/quick/stop", methods=["POST"])
def quick_stop():
    """Stop the running Quick Download."""
    if _quick_running():
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(_quick["proc"].pid), "/T", "/F"], capture_output=True, creationflags=CREATE_NO_WINDOW)
        else:
            _quick["proc"].terminate()
        flash("Quick download stopped.", "success")
    return redirect(url_for("quick_download"))


@app.route("/quick/recent")
def quick_recent():
    """The newest pictures/videos from Quick Download."""
    items = _recent_files(QUICK_LOG, DOWNLOADS_ROOT)
    for it in items:
        it["url"] = url_for("media_file", subpath=it["rel"])
    return jsonify({"items": items})


@app.route("/media/<path:subpath>")
def media_file(subpath):
    """Serve a downloaded file from the default downloads folder (for Quick Download previews)."""
    return send_from_directory(DOWNLOADS_ROOT, subpath)


# ── Config page ─────────────────────────────────────────────────────────────────
@app.route("/config", methods=["GET", "POST"])
def config_page():
    """The Config page (GET) and every form on it (POST, chosen by the 'action' field):
    gallery-dl config save/reset, task settings, Kavita install/start/stop, library and Organise & tag,
    UI look, password, recycle bin and notifications. Each action redirects back to its tab.
    """
    ensure_data_dirs()
    text = read_text(CONFIG_FILE)
    err_line = err_col = None
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "save":
            text = request.form.get("config_text", "")
            try:
                if text.strip():
                    json.loads(text)
                write_text(CONFIG_FILE, text)
                flash("Config saved.", "success")
            except json.JSONDecodeError as exc:
                err_line, err_col = exc.lineno, exc.colno
                flash(f"Not saved - the config is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno}).", "error")
        elif action == "reset":
            try:
                with urllib.request.urlopen(DEFAULT_CONFIG_URL, timeout=15) as r:
                    text = r.read().decode("utf-8")
                shutil.copy2(CONFIG_FILE, CONFIG_FILE + dt.datetime.now().strftime(".%Y%m%d-%H%M%S.bak")) if os.path.exists(CONFIG_FILE) else None
                write_text(CONFIG_FILE, text)
                flash("Loaded gallery-dl's example config (your previous file was backed up next to it).", "success")
            except Exception as exc:
                flash(f"Could not download the example config: {exc}", "error")
        elif action == "task_settings":
            try:
                _set_task_max_concurrent(int(request.form.get("task_concurrent_max", "5")))
                low = request.form.get("low_disk_gb")
                if low not in (None, ""):
                    write_text(LOW_DISK_FILE, f"{max(0.0, float(low)):g}")
                write_text(WATCHDOG_FILE, json.dumps({
                    "stall_min": max(0, min(1440, int(request.form.get("stall_min", "15") or 0))),
                    "stall_restarts": max(0, min(10, int(request.form.get("stall_restarts", "2") or 0))),
                    "resume": request.form.get("resume") == "1"}))
                if os.name == "nt":
                    _set_autostart(request.form.get("autostart") == "1")
                write_text(AUTO_RETRY_FILE, json.dumps({
                    "tries": max(0, min(10, int(request.form.get("auto_retry_tries", "2") or 0))),
                    "wait_min": max(1, min(1440, int(request.form.get("auto_retry_wait", "10") or 10)))}))
                flash("Task settings saved.", "success")
            except ValueError:
                flash("Please enter numbers only.", "error")
        elif action == "kavita_install":
            user, pw = request.form.get("k_user", "").strip(), request.form.get("k_password", "")
            comics = (request.form.get("k_comics", "").strip().strip('"').replace("\\", "/")
                      or _library_settings().get("comics_folder") or "%APPDIR%/library/Comics")
            if _KAVITA_JOB["running"]:
                flash("Kavita is already being installed.", "info")
            elif os.name != "nt":
                flash("The one-click Kavita install is for Windows.", "error")
            elif not os.path.exists(KAVITA_EXE) and (not re.fullmatch(r"[A-Za-z0-9._-]{3,30}", user) or len(pw) < 6):
                flash("Pick a username (3-30 letters/numbers) and a password of at least 6 characters.", "error")
            elif not os.path.isabs(_expand_root(comics)):
                flash("The comics folder must be a full path, for example E:/Comics", "error")
            else:
                threading.Thread(target=_kavita_install, args=(user, pw, comics), daemon=True).start()
                flash("Installing Kavita - this page shows the progress.", "success")
        elif action in ("kavita_start", "kavita_stop", "kavita_remove", "kavita_autostart"):
            if action == "kavita_start":
                try:
                    ok, why = _kavita_start(), "Kavita didn't start."
                except RuntimeError as exc:
                    ok, why = False, str(exc)
                flash("Kavita is running." if ok else why, "success" if ok else "error")
            elif action == "kavita_stop":
                _kavita_stop()
                flash("Kavita stopped.", "success")
            elif action == "kavita_autostart":
                s = _library_settings()
                s["kavita_autostart"] = request.form.get("on") == "1"
                write_text(LIBRARY_FILE, json.dumps(s, indent=2))
                flash("Saved.", "success")
            else:
                _kavita_stop()
                time.sleep(1)
                shutil.rmtree(KAVITA_DIR, ignore_errors=True)
                s = _library_settings()
                s.update(kavita_url="", kavita_key="", kavita_autostart=False)
                write_text(LIBRARY_FILE, json.dumps(s, indent=2))
                flash("Kavita removed. Your comics folder and its files were kept.", "success")
        elif action in ("library_settings", "library_test"):
            s = {**_library_settings(), "comicinfo": request.form.get("comicinfo") == "1",
                 "kavita_url": request.form.get("kavita_url", "").strip().rstrip("/"),
                 "kavita_key": request.form.get("kavita_key", "").strip() or _library_settings().get("kavita_key", "")}
            if s["kavita_url"] and not s["kavita_url"].startswith(("http://", "https://")):
                flash("The Kavita address must start with http:// (for example http://127.0.0.1:5000).", "error")
            else:
                write_text(LIBRARY_FILE, json.dumps(s, indent=2))
                if action == "library_test":
                    problem = _library_rescan()
                    flash("Kavita is rescanning its libraries." if not problem else f"Rescan failed: {problem}",
                          "success" if not problem else "error")
                else:
                    flash("Library settings saved.", "success")
        elif action == "organise_now":
            if _ORG_JOB["running"]:
                flash("The library is already being organised - progress is shown below.", "info")
            elif not os.path.isdir(_expand_root(_library_settings().get("comics_folder", ""))):
                flash("Set up the comics folder first (Kavita section).", "error")
            else:
                threading.Thread(target=_organise_library, kwargs={"full": True, "reason": "started by you"},
                                 daemon=True).start()
                flash("Organising the library in the background - the bell shows when it's done.", "success")
        elif action == "organise_settings":
            s = _library_settings()
            s.update(organise_auto=request.form.get("organise_auto") == "1",
                     organise_by_artist=request.form.get("organise_by_artist") == "1")
            write_text(LIBRARY_FILE, json.dumps(s, indent=2))
            flash("Saved.", "success")
        elif action == "comicinfo_backfill":
            folder = _expand_root(request.form.get("folder", "").strip().strip('"').replace("\\", "/"))
            if not folder or not os.path.isdir(folder):
                flash("That folder doesn't exist.", "error")
            else:
                threading.Thread(target=_backfill_comicinfo, args=(folder,), daemon=True).start()
                flash("Adding ComicInfo.xml in the background - the bell shows when it's done.", "success")
        elif action == "ui_save":
            write_text(UI_FILE, json.dumps(_ui_clean(request.form), indent=2))
            for which, field in (("page", "bg_file"), ("panel", "panel_file")):
                up = request.files.get(field)
                if not (up and up.filename):
                    continue
                ext = os.path.splitext(up.filename)[1].lower().lstrip(".").replace("jpeg", "jpg")
                data = up.read(10 * 1024 * 1024 + 1)
                magic = {"jpg": b"\xff\xd8", "png": b"\x89PNG", "gif": b"GIF8", "webp": b"RIFF"}
                if ext not in magic or not data.startswith(magic[ext]):
                    flash(f"The {which} picture must be a .jpg, .png, .webp or .gif file.", "error")
                elif len(data) > 10 * 1024 * 1024:
                    flash(f"The {which} picture is too large (max 10 MB).", "error")
                else:
                    old = _ui_picture(which)
                    if old:
                        os.remove(old)
                    with open(os.path.join(CONFIG_ROOT, f"{_UI_PICS[which]}.{ext}"), "wb") as f:
                        f.write(data)
            flash("Look saved.", "success")
        elif action in ("ui_reset", "ui_bg_remove", "ui_panel_remove"):
            if action == "ui_reset":
                try:
                    os.remove(UI_FILE)
                except OSError:
                    pass
            for which in (("page", "panel") if action == "ui_reset" else ("panel",) if action == "ui_panel_remove" else ("page",)):
                old = _ui_picture(which)
                if old:
                    os.remove(old)
            flash({"ui_reset": "Back to the standard look.", "ui_bg_remove": "Page picture removed.",
                   "ui_panel_remove": "Panel picture removed."}[action], "success")
        elif action == "password_set":
            pw, pw2 = request.form.get("password", ""), request.form.get("password2", "")
            if len(pw) < 4:
                flash("Use at least 4 characters.", "error")
            elif pw != pw2:
                flash("The two passwords don't match.", "error")
            else:
                write_text(PASSWORD_FILE, generate_password_hash(pw))
                session.permanent = True
                session["signed_in"] = True
                flash("Password set. Other browsers and devices must sign in (stays signed in for 30 days).", "success")
        elif action == "password_clear":
            try:
                os.remove(PASSWORD_FILE)
            except OSError:
                pass
            flash("Password removed - no sign-in needed.", "success")
        elif action == "trash_restore":
            tid = request.form.get("trash_id", "")
            src = os.path.join(TRASH_ROOT, tid)
            if "/" in tid or "\\" in tid or not os.path.isdir(src):
                flash("That deleted task is no longer in the recycle bin.", "error")
            else:
                slug = tid.rpartition("__")[0]
                dest_slug, n = slug, 2
                while os.path.exists(os.path.join(TASKS_ROOT, dest_slug)):
                    dest_slug, n = f"{slug}-{n}", n + 1
                shutil.move(src, os.path.join(TASKS_ROOT, dest_slug))
                cron = read_text(os.path.join(TASKS_ROOT, dest_slug, "cron.txt")).strip()
                if cron:
                    _reschedule_task(dest_slug, cron)
                _invalidate_task_cache()
                flash(f"Restored '{read_text(os.path.join(TASKS_ROOT, dest_slug, 'name.txt')).strip() or dest_slug}'.", "success")
        elif action in ("notify_settings", "notify_test"):
            s = {"ntfy": request.form.get("ntfy", "").strip(), "discord": request.form.get("discord", "").strip()}
            for k in ("on_finish", "on_fail", "on_lowdisk", "on_all_done"):
                s[k] = request.form.get(k) == "1"
            if any(u and not u.startswith(("https://", "http://")) for u in (s["ntfy"], s["discord"])):
                flash("Notification addresses must start with https://", "error")
            else:
                write_text(NOTIFY_FILE, json.dumps(s, indent=2))
                if action == "notify_test":
                    if not (s["ntfy"] or s["discord"]):
                        flash("Add an ntfy topic or a Discord webhook first.", "warning")
                    else:
                        errs = _send_notification(f"{APP_NAME} test", "Notifications are working.", "bell", s)
                        flash("Test sent." if not errs else "Test failed - " + "; ".join(errs), "success" if not errs else "error")
                else:
                    flash("Notification settings saved.", "success")
        if action not in ("save",) or err_line is None:
            if action != "save":
                return redirect(url_for("config_page") + {"task_settings": "#tabScheduler", "notify_settings": "#tabNotify",
                                                           "notify_test": "#tabNotify"}.get(action, ""))
    return render_template("config.html", config_text=text, config_path=CONFIG_FILE, config_error_line=err_line,
                           config_error_col=err_col, task_concurrent_max=_task_max_concurrent, low_disk_gb=_low_disk_gb(),
                           auto_retry=_auto_retry_settings(), trash=_trash_list(), watchdog=_watchdog_settings(),
                           autostart=os.path.exists(_startup_file()), is_windows=os.name == "nt",
                           has_password=bool(_password_hash()), library=_library_settings(), kavita=_kavita_state(), organise=dict(_ORG_JOB, **_organise_settings()),
                           ui=_ui_settings(), ui_fonts=UI_FONTS, ui_colours=UI_COLOURS, ui_has_bg=bool(_ui_background_file()),
                           ui_has_panel=bool(_ui_picture("panel")), ui_fits=UI_FITS,
                           ui_roles=UI_ROLES, ui_weights=UI_WEIGHTS,
                           notify=_notify_settings(), tasks=load_tasks(), gdl_version=_get_tool_version("gallery-dl"),
                           ytdlp_version=_get_tool_version("yt-dlp"), origin=_origin_credit(), **_oauth_context())


# About tab: credit for the project this app is based on (data in tools/vendor-licenses/origin.json) and licence texts
def _origin_credit() -> dict:
    """Credit details of the project this app is based on, from tools/vendor-licenses/origin.json
    ({} when the file is missing or incomplete). Shown on the About tab.
    """
    try:
        o = json.loads(read_text(os.path.join(APP_ROOT, "tools", "vendor-licenses", "origin.json")) or "{}")
        return o if o.get("name") and o.get("url", "").startswith("https://") else {}
    except (OSError, ValueError):
        return {}


@app.route("/about/licence/<path:name>")
def about_licence(name):
    """Show LICENSE, THIRD-PARTY-NOTICES.txt or a file from LICENSES/ as plain text."""
    if name in ("LICENSE", "THIRD-PARTY-NOTICES.txt"):
        path = os.path.join(APP_ROOT, name)
    else:
        base = os.path.realpath(os.path.join(APP_ROOT, "LICENSES"))
        path = os.path.realpath(os.path.join(base, name))
        if not path.startswith(base + os.sep):
            return "Not found", 404
    if not os.path.isfile(path):
        return "Not found", 404
    return Response(read_text(path) or "", mimetype="text/plain; charset=utf-8")


# Tool updates (gallery-dl / yt-dlp from PyPI)
def _pypi_latest(pkg: str) -> str:
    """Latest version of a package on PyPI (needs internet; raises on failure)."""
    with urllib.request.urlopen(f"https://pypi.org/pypi/{pkg}/json", timeout=15) as r:
        return json.load(r)["info"]["version"]


def _vtuple(v: str):
    """Version text -> tuple of numbers for comparing ('1.32.21' -> (1, 32, 21))."""
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


@app.route("/api/tools/check-update")
def api_tools_check_update():
    """Compare installed gallery-dl / yt-dlp with PyPI and list running tasks (which would block updating)."""
    out = []
    for pkg in ("gallery-dl", "yt-dlp"):
        cur = _get_tool_version(pkg)
        try:
            latest = _pypi_latest(pkg)
        except Exception as exc:
            return jsonify({"error": f"Could not reach PyPI ({exc})"}), 502
        out.append({"package": pkg, "installed": cur, "latest": latest,
                    "update": cur == "not installed" or _vtuple(latest) > _vtuple(cur)})
    return jsonify({"tools": out, "busy": [t["name"] for t in load_tasks() if t["status"] == "running"]})


@app.route("/api/tools/update", methods=["POST"])
def api_tools_update():
    """Update gallery-dl or yt-dlp with pip inside the app's own Python."""
    pkg = (request.get_json(silent=True) or {}).get("package", "")
    if pkg not in ("gallery-dl", "yt-dlp"):
        return jsonify({"error": "Unknown package"}), 400
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "--no-warn-script-location", "-q", pkg],
                       capture_output=True, text=True, timeout=300, creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        return jsonify({"error": (r.stderr or r.stdout).strip()[-400:]}), 500
    return jsonify({"ok": True, "version": _get_tool_version(pkg)})


# Config updates: new options in gallery-dl's example config for sites you already configured
def _pairs(text: str):
    """Parse JSON keeping key order and comments-as-keys: every object becomes a list of (key, value)."""
    return json.loads(text, object_pairs_hook=lambda kv: kv)


def _dump_pairs(obj, indent=0) -> str:
    """Write a _pairs() structure back as indented JSON (the reverse of _pairs)."""
    pad, inner = " " * indent, " " * (indent + 4)
    if isinstance(obj, list) and (not obj or (isinstance(obj[0], tuple) and len(obj[0]) == 2 and isinstance(obj[0][0], str))):
        if not obj:
            return "{}"
        body = ",\n".join(f"{inner}{json.dumps(k)}: {_dump_pairs(v, indent + 4)}" for k, v in obj)
        return "{\n" + body + "\n" + pad + "}"
    if isinstance(obj, list):
        return "[" + ", ".join(_dump_pairs(v, indent + 4) for v in obj) + "]"
    return json.dumps(obj, ensure_ascii=False)


def _is_obj(v):
    """True when a _pairs() value is a JSON object (a list of (key, value) tuples)."""
    return isinstance(v, list) and (not v or (isinstance(v[0], tuple) and len(v[0]) == 2))


def _missing_options():
    """Options in gallery-dl's example config that are missing for sites already in your config.
    Returns (your config as pairs, {site: [(key, value), ...]}).
    """
    with urllib.request.urlopen(DEFAULT_CONFIG_URL, timeout=15) as r:
        example = _pairs(r.read().decode("utf-8"))
    mine = _pairs(read_text(CONFIG_FILE) or "{}")
    ex_ext = dict(dict(example).get("extractor") or [])
    my_ext = dict(dict(mine).get("extractor") or [])
    missing = {}
    for site, opts in my_ext.items():
        if site in ex_ext and _is_obj(opts) and _is_obj(ex_ext[site]):
            have = {k for k, _ in opts}
            add = [(k, v) for k, v in ex_ext[site] if k != "#" and k not in have]
            if add:
                missing[site] = add
    return mine, missing


@app.route("/api/config/check-update")
def api_config_check_update():
    """Report which configured sites have new options in gallery-dl's example config."""
    try:
        _, missing = _missing_options()
    except Exception as exc:
        return jsonify({"error": f"Could not check ({exc})"}), 502
    return jsonify({"up_to_date": not missing, "sites": {s: [k for k, _ in v] for s, v in missing.items()}})


@app.route("/api/config/apply-update", methods=["POST"])
def api_config_apply_update():
    """Add those new options to gallery-dl.conf (a dated backup is made first)."""
    try:
        mine, missing = _missing_options()
    except Exception as exc:
        return jsonify({"error": f"Could not check ({exc})"}), 502
    if not missing:
        return jsonify({"ok": True, "added": 0})
    backup = CONFIG_FILE + dt.datetime.now().strftime(".%Y%m%d-%H%M%S.bak")
    shutil.copy2(CONFIG_FILE, backup)
    added = 0
    for i, (k, v) in enumerate(mine):
        if k == "extractor" and _is_obj(v):
            for j, (site, opts) in enumerate(v):
                if site in missing:
                    v[j] = (site, opts + missing[site])
                    added += len(missing[site])
    write_text(CONFIG_FILE, _dump_pairs(mine) + "\n")
    return jsonify({"ok": True, "added": added, "backup": os.path.basename(backup)})


# Backup & restore of tasks + config
@app.route("/config/backup", methods=["POST"])
def config_backup():
    """Download a .zip of the chosen tasks (without lock/pid files) and optionally gallery-dl.conf."""
    slugs = [s for s in request.form.getlist("slugs") if _task_dir_or_404(s)]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for s in slugs:
            tf = os.path.join(TASKS_ROOT, s)
            for base, _, files in os.walk(tf):
                for fn in files:
                    if fn not in ("lock", "pid"):
                        full = os.path.join(base, fn)
                        z.write(full, "tasks/" + os.path.relpath(full, TASKS_ROOT).replace("\\", "/"))
        if request.form.get("include_config") == "1" and os.path.exists(CONFIG_FILE):
            z.write(CONFIG_FILE, "config/gallery-dl.conf")
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=f"{APP_NAME.lower()}-backup-{dt.datetime.now():%Y-%m-%d}.zip")


@app.route("/config/restore", methods=["POST"])
def config_restore():
    """Restore tasks and/or the config from a backup .zip made by config_backup."""
    f = request.files.get("backup_zip")
    if not f or not f.filename:
        flash("Choose a backup .zip first.", "error")
        return redirect(url_for("config_page") + "#tabBackup")
    restored, cfg = set(), False
    try:
        with zipfile.ZipFile(f.stream) as z:
            for info in z.infolist():
                name = info.filename.replace("\\", "/")
                if info.is_dir() or ".." in name.split("/") or name.startswith("/"):
                    continue
                if name.startswith("tasks/") and name.count("/") >= 2 and is_valid_slug(name.split("/")[1]):
                    dest = os.path.join(TASKS_ROOT, *name.split("/")[1:])
                    restored.add(name.split("/")[1])
                elif name == "config/gallery-dl.conf":
                    dest, cfg = CONFIG_FILE, True
                else:
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with z.open(info) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
    except zipfile.BadZipFile:
        flash("That file is not a valid backup .zip.", "error")
        return redirect(url_for("config_page") + "#tabBackup")
    for s in restored:
        cron = read_text(os.path.join(TASKS_ROOT, s, "cron.txt")).strip()
        if cron and croniter.is_valid(cron):
            _reschedule_task(s, cron)
    _invalidate_task_cache()
    flash(f"Restored {len(restored)} task(s){' and the gallery-dl config' if cfg else ''}.", "success")
    return redirect(url_for("config_page") + "#tabBackup")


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


# ── Start-up ────────────────────────────────────────────────────────────────────
def _startup():
    """Runs once when the app starts: clear lock files left from last time, load schedules, start the
    background jobs (disk guard, keep-awake, stall guard, Organise & tag, recycle bin), resume interrupted
    tasks if that's switched on, and start Kavita if set to.
    """
    ensure_data_dirs()
    interrupted = sorted(os.path.basename(os.path.dirname(lf)) for lf in glob.glob(os.path.join(TASKS_ROOT, "*", "lock"))
                         if not os.path.exists(os.path.join(os.path.dirname(lf), "stopped")))
    for lf in glob.glob(os.path.join(TASKS_ROOT, "*", "lock")) + glob.glob(os.path.join(TASKS_ROOT, "*", "pid")):
        try:
            os.remove(lf)   # left over from a previous session: nothing is running yet
        except OSError:
            pass
    _load_schedules()
    _scheduler.add_job(_low_disk_guard, "interval", seconds=60, id="low_disk_guard", replace_existing=True,
                       max_instances=1, coalesce=True)
    _scheduler.add_job(_keep_awake, "interval", seconds=30, id="keep_awake", replace_existing=True,
                       max_instances=1, coalesce=True)
    _scheduler.add_job(_stall_guard, "interval", seconds=60, id="stall_guard", replace_existing=True,
                       max_instances=1, coalesce=True)
    if interrupted and _watchdog_settings().get("resume"):
        _scheduler.add_job(_resume_interrupted, "date", run_date=dt.datetime.now() + dt.timedelta(seconds=10),
                           args=[interrupted], id="resume_interrupted", replace_existing=True)
    if os.name == "nt" and os.path.exists(_startup_file()):
        _set_autostart(True)   # keep the Startup entry pointing at this folder if it moved
    _scheduler.add_job(_organise_auto_quick, "interval", minutes=10, id="organise_quick", replace_existing=True,
                       max_instances=1, coalesce=True)
    _scheduler.add_job(_organise_auto_full, CronTrigger(day_of_week="sun", hour=4), id="organise_full",
                       replace_existing=True, max_instances=1, coalesce=True)
    _scheduler.add_job(_purge_trash, "interval", hours=6, id="purge_trash", replace_existing=True,
                       next_run_time=dt.datetime.now())
    _scheduler.start()
    _kavita_on_startup()
    log.info("%s %s started - %d task(s), %d schedule(s)", APP_NAME, APP_VERSION, len(load_tasks()),
             len([j for j in _scheduler.get_jobs() if j.id.startswith("task:")]))


_startup()
