# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Paths, constants and small helpers shared by everything: reading/writing text files, task folder
names, portable '%APPDIR%' paths and where OAuth logins are cached. Uses nothing else in ssr.
"""
import logging
import os
import re
import sqlite3
import sys


APP_NAME = "Simple Site Rip"
APP_VERSION = "1.5.0"
# The command a new task starts with. The download archive records finished galleries so later runs skip them.
NEW_TASK_COMMAND = "gallery-dl --download-archive archive.sqlite --input-file urls.txt"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the app/ folder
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
