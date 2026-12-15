# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Web routes for the Config page: every settings form, the About tab and licence texts, tool and
config updates, backup/restore, and Organise & tag / Kavita status.
"""
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

from croniter import croniter
from flask import Response, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import generate_password_hash

from . import engine   # read engine's run counters live (they change while running)
from .common import (
    APP_NAME, APP_ROOT, CONFIG_FILE, CONFIG_ROOT, CREATE_NO_WINDOW, DEFAULT_CONFIG_URL, TASKS_ROOT,
    _expand_root, _get_tool_version, ensure_data_dirs, is_valid_slug, read_text, write_text)
from .messages import NOTIFY_FILE, _notify_settings, _send_notification
from .library import (
    LIBRARY_FILE, _ORG_JOB, _backfill_comicinfo, _library_rescan, _library_settings, _organise_library,
    _organise_settings)
from .kavita import KAVITA_DIR, KAVITA_EXE, _KAVITA_JOB, _kavita_install, _kavita_start, _kavita_state, _kavita_stop
from .videotools import (
    _VIDEO_TOOLS_JOB, _save_jellyfin_files, _save_video_folder, _video_settings, _video_folder, _video_tools_install, _video_tools_remove,
    _video_tools_state)
from .readingtools import _series_quiet_months, _set_series_quiet_months
from .engine import (
    AUTO_RETRY_FILE, LOW_DISK_FILE, TASK_FORM_FILE, TRASH_ROOT, WATCHDOG_FILE, _auto_retry_settings,
    _invalidate_task_cache, _low_disk_gb, _reschedule_task, _set_task_max_concurrent, _set_task_site_max, _task_form_settings, _trash_list,
    _watchdog_settings, load_tasks)
from .web import (
    PASSWORD_FILE, UI_COLOURS, UI_FILE, UI_FITS, UI_FONTS, UI_ROLES, UI_WEIGHTS, _UI_PICS, _password_hash,
    _ui_background_file, _ui_clean, _ui_picture, _ui_settings, app)
from .startup import _set_autostart, _startup_file
from .routes_tasks import _task_dir_or_404
from .routes_logins import _oauth_context


@app.route("/api/library/organise/status")
def api_organise_status():
    """Progress of the current or last Organise & tag run (polled by the Library tab)."""
    return jsonify(dict(_ORG_JOB))


@app.route("/api/video-tools/status")
def api_video_tools_status():
    """Video tools (ffmpeg, deno) status and install progress as JSON (see _video_tools_state)."""
    return jsonify(_video_tools_state())


@app.route("/api/kavita/status")
def api_kavita_status():
    """Kavita status as JSON (see _kavita_state)."""
    return jsonify(_kavita_state())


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
                _set_task_site_max(int(request.form.get("task_site_max", "2") or 2))
                _set_series_quiet_months(int(request.form.get("series_quiet_months", "6") or 0))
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
                write_text(TASK_FORM_FILE, json.dumps({"show_gdl_options": request.form.get("show_gdl_options") == "1"}))
                flash("Task settings saved.", "success")
            except ValueError:
                flash("Please enter numbers only.", "error")
        elif action == "video_tools_install":
            if _VIDEO_TOOLS_JOB["running"]:
                flash("The video tools are already being installed.", "info")
            else:
                threading.Thread(target=_video_tools_install, daemon=True).start()
                flash("Downloading the video tools - this page shows the progress.", "success")
        elif action == "video_tools_remove":
            _video_tools_remove()
            flash("Video tools removed. Your videos were kept.", "success")
        elif action == "video_folder":
            problem = _save_video_folder(request.form.get("video_folder", ""))
            flash(problem or "Video & audio folder saved. New video tasks download there.", "error" if problem else "success")
        elif action == "video_jellyfin":
            on = request.form.get("jellyfin_files") == "1"
            _save_jellyfin_files(on)
            flash("Jellyfin / Kodi files are " + ("on: added after each video task run." if on else "off."), "success")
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
                 "series_names": request.form.get("series_names") == "1",
                 "series_lookup": request.form.get("series_lookup") == "1",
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
                           config_error_col=err_col, task_concurrent_max=engine._task_max_concurrent, task_site_max=engine._task_site_max, series_quiet_months=_series_quiet_months(), low_disk_gb=_low_disk_gb(),
                           auto_retry=_auto_retry_settings(), task_form=_task_form_settings(), trash=_trash_list(), watchdog=_watchdog_settings(),
                           autostart=os.path.exists(_startup_file()), is_windows=os.name == "nt",
                           has_password=bool(_password_hash()), library=_library_settings(), kavita=_kavita_state(), video_tools=_video_tools_state(), video_folder=_video_folder(), video_jellyfin=bool(_video_settings().get("jellyfin_files")), organise=dict(_ORG_JOB, **_organise_settings()),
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
    # yt-dlp only accepts the matching version of its YouTube challenge solver (yt-dlp-ejs), so they update
    # together; a new yt-dlp with the old solver loses most YouTube formats ("n challenge solving failed").
    pkgs = [pkg, "yt-dlp-ejs"] if pkg == "yt-dlp" else [pkg]
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "--no-warn-script-location", "-q", *pkgs],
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
