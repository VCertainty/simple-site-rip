# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Web routes for the Tasks and Today pages: task list, create/edit, buttons, bulk actions, logs,
run timeline and reports, previews and the message bell.
"""
import datetime as dt
import json
import os
import re
import shlex
import shutil
import time
from pathlib import Path

from croniter import croniter
from flask import Response, flash, jsonify, redirect, render_template, request, send_file, send_from_directory, url_for

from . import engine   # read engine's run counters live (they change while running)
from .common import (
    APP_NAME, APP_VERSION, CONFIG_FILE, NEW_TASK_COMMAND, CONFIG_ROOT, DOWNLOADS_ROOT, OAUTH_SITES, TASKS_ROOT, _BASE,
    _archived_logs_dir, _expand_root, _tail_lines, _to_portable, ensure_data_dirs, is_valid_slug, read_text,
    slugify, write_text)
from .messages import _MESSAGES_LOCK, _load_messages, _messages_path
from .logparse import (
    LOG_TAIL_LINES, _compact_run, _download_progress, _failed_urls, _flag_value, _parse_run, _recent_files, _split_cmd,
    _strip_flag, _task_destination, _task_progress)
from .library import THUMBS_DIR, _thumb_key
from .videotools import (
    VIDEO_QUALITIES, TASK_VIDEO_DEFAULTS, _clean_video_options, _is_video_url, _video_folder,
    _video_tools_state)
from .readingtools import (
    READING_DEFAULTS, READING_FILE, SERIES_FILE, _clean_reading_options, _missing_chapters, _record_series,
    _replace_domain, _write_refetch_input)
from .engine import (
    _ARCHIVED_LOG_RE, _duplicate_note, _invalidate_task_cache, _reschedule_task, _start_task, _stop_task,
    _task_form_settings, _trash_task, _unschedule_task, load_tasks)
from .troubleshoot import _troubleshooting_zip
from .web import app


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


@app.route("/api/url-kind")
def api_url_kind():
    """'video' when a link is for a video site (handled by yt-dlp), else 'reading'. Pre-selects the task type."""
    return jsonify({"kind": "video" if _is_video_url(request.args.get("url", "")) else "reading"})


@app.route("/api/site-kinds")
def api_site_kinds():
    """Extra site domains for the Command-box recommendations, kept out of the page code."""
    try:
        return jsonify(json.loads(read_text(os.path.join(CONFIG_ROOT, "site_kinds.json")) or "{}"))
    except ValueError:
        return jsonify({})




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
    """The latest run as a per-gallery timeline (Details tab), plus the percent of the file downloading now."""
    if not is_valid_slug(slug) or not os.path.isdir(os.path.join(TASKS_ROOT, slug)):
        return jsonify({"error": "Task not found"}), 404
    tf = os.path.join(TASKS_ROOT, slug)
    return jsonify({"run": _compact_run(_parse_run(tf)), "download": _download_progress(tf)})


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
                           task_concurrent_max=engine._task_max_concurrent, new_task_command=NEW_TASK_COMMAND,
                           show_gdl_options=_task_form_settings()["show_gdl_options"],
                           video_folder=_expand_root(_video_folder()), video_qualities=VIDEO_QUALITIES,
                           video_defaults=TASK_VIDEO_DEFAULTS, video_tools=_video_tools_state()["installed"])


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

    kind = "video" if f.get("kind") == "video" else "reading"
    dest = f.get("destination", "").strip().strip('"').replace("\\", "/")
    if not dest and kind == "video":   # video & audio tasks have their own default folder (Config > Video & audio)
        dest = _video_folder()
    if dest:
        if not os.path.isabs(_expand_root(dest)):
            flash("Download folder must be a full path, for example E:/Downloads", "error")
            return redirect(back)
        try:
            os.makedirs(_expand_root(dest), exist_ok=True)
        except OSError as exc:
            flash(f"Can't use download folder '{dest}': {exc}", "error")
            return redirect(back)

    move_to = f.get("move_to", "").strip().strip('"').replace("\\", "/") if kind == "reading" else ""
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
    parts = _split_cmd(f.get("command", "").strip() or NEW_TASK_COMMAND)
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
        video_json = json.dumps(_clean_video_options(f)) if kind == "video" else ""
        reading = _clean_reading_options(f) if kind != "video" else READING_DEFAULTS
        reading_json = json.dumps(reading) if reading != READING_DEFAULTS else ""   # no file while unset
        for fname, value in (("cron.txt", schedule), ("oauth_site.txt", oauth_site), ("move_to.txt", move_to),
                             ("kind.txt", "video" if kind == "video" else ""), ("video.json", video_json),
                             (READING_FILE, reading_json)):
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
    elif action == "fetch_missing":   # one series' missing chapters, from the task details
        series = request.form.get("series", "")
        try:
            numbers = [int(n) for n in request.form.get("chapters", "").split(",") if n.strip()]
        except ValueError:
            numbers = []
        input_file = _write_refetch_input(tf, series, numbers)
        if not input_file:
            flash("Can't fetch those chapters: run the task once so it learns which link this series comes from.",
                  "error")
        else:
            ok, msg = _start_task(slug, input_file=input_file)
            flash(f"Fetching {len(numbers)} missing chapter(s) of {series}." if ok else msg,
                  "success" if ok else "error")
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
        # Every settings file the task form saves (see the save loop above), or the copy silently loses them:
        # without kind.txt + video.json a video task turns into a gallery-dl task ("Unsupported URL").
        for fname in ("urls.txt", "urls_source.txt", "command.txt", "cron.txt", "cookies.txt", "oauth_site.txt",
                      "timeout.txt", "move_to.txt", "kind.txt", "video.json", READING_FILE):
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


@app.route("/tasks/replace-domain", methods=["POST"])
def replace_domain():
    """Swap a site's old domain for its new one in every task's links (sites move address often)."""
    result = _replace_domain(request.form.get("old", ""), request.form.get("new", ""),
                             force=request.form.get("force") == "1")
    if result["problem"]:
        flash(result["problem"], "error")
    else:
        _invalidate_task_cache()
        names = ", ".join(result["tasks"][:5]) + (" …" if len(result["tasks"]) > 5 else "")
        flash(f"Changed {result['links']} link(s) in {len(result['tasks'])} task(s): {names}.", "success")
    return redirect(url_for("tasks"))


# ── Task APIs ───────────────────────────────────────────────────────────────────
@app.route("/api/tasks/<slug>/missing-chapters")
def api_missing_chapters(slug):
    """Gaps in the chapter numbers of each series this task downloads (see readingtools._missing_chapters)."""
    tf = os.path.join(TASKS_ROOT, slug)
    if not is_valid_slug(slug) or not os.path.isdir(tf):
        return jsonify({"error": "Task not found."}), 404
    if not os.path.exists(os.path.join(tf, SERIES_FILE)):   # tasks run before this feature: learn from the last run
        _record_series(tf, _parse_run(tf))
    return jsonify({"series": _missing_chapters(tf)})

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
    return jsonify({"running": engine._tasks_running, "queued": engine._tasks_queued, "max_concurrent": engine._task_max_concurrent})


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
