# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""The Flask app itself, the optional password, and the custom look (Config > UI).
The page routes live in the routes_*.py modules, which register on this app.
"""
import datetime as dt
import json
import os
import re
import secrets
import time

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash

from .common import APP_NAME, APP_VERSION, CONFIG_ROOT, HERE, read_text
from .library import _library_settings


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
