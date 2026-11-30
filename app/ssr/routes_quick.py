# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Web routes for Quick Download (one URL, no task).
"""
import datetime as dt
import os
import re
import subprocess
import sys

from flask import flash, jsonify, redirect, render_template, request, send_file, send_from_directory, url_for

from .common import (
    CONFIG_FILE, CONFIG_ROOT, CREATE_NO_WINDOW, DOWNLOADS_ROOT, _tail_lines, ensure_data_dirs, write_text)
from .logparse import LOG_TAIL_LINES, _recent_files
from .engine import load_tasks
from .web import app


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
