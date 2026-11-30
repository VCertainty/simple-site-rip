# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""The troubleshooting bundle (Details > Tools > Download Logs): a report plus logs, with logins removed.
"""
import datetime as dt
import io
import json
import os
import re
import sqlite3
import time
import zipfile

from . import engine   # read engine's run counters live (they change while running)
from .common import (
    APP_NAME, CONFIG_FILE, CONFIG_ROOT, TASKS_ROOT, _ANSI_RE, _archived_logs_dir, _get_tool_version, read_text)
from .logparse import _archive_path, _fmt_duration, _parse_run, _split_cmd, _task_destination
from .engine import _free_gb, _low_disk_gb, load_tasks


_SECRET_KEY_RE = re.compile(r'("(?:[^"\\]*(?:password|passwd|token|secret|api[-_]?key|cookie|session|refresh|access)[^"\\]*)"\s*:\s*)"([^"]+)"', re.I)
_COOKIES_OBJ_RE = re.compile(r'("cookies"\s*:\s*)\{[^{}]*\}', re.I)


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
    w(f"Limits:           {engine._task_max_concurrent} tasks at once, low-disk stop below {_low_disk_gb():g} GB")
    w(f"Now:              {engine._tasks_running} running, {engine._tasks_queued} queued")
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
