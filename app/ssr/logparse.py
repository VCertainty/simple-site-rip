# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Reading gallery-dl's output: command-line flags, progress, failed URLs, the per-gallery run
timeline (_parse_run), run reports and the newest downloaded files.
"""
import datetime as dt
import json
import os
import re
import shlex
import shutil
import sqlite3
import time
import urllib.request
from typing import Optional

from .common import (
    APP_NAME, DOWNLOADS_ROOT, IMAGE_EXTS, RECENT_ITEMS, VIDEO_EXTS, _ANSI_RE, _expand_root, _tail_lines, log,
    read_text)


# ============================================================================
# ── Task helpers: download folder, progress, failed URLs, partial cleanup ────
_PROGRESS_RE = re.compile(r'^\[(\d+)/(\d+)\] (\S+)', re.M)
_PATH_LINE_RE = re.compile(r'^(?:# )?([A-Za-z]:[\\/].+|/[^ ].+)$')
_FAIL_RE = re.compile(r'\[error\]|Traceback \(most recent|Failed to download', re.I)
_LOG_PARSE_CACHE: dict = {}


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
            log.warning("Could not remove partial archive %s", zpath, exc_info=True)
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


# ── Run tracking: per-gallery timeline (Details tab) and run reports (Stats tab) ──
RUNS_KEEP = 20
LOG_TAIL_LINES = 500
_EVENT_RE = re.compile(r'\[error\]|\[warning\]|429 Too Many|Waiting for|Simple Site Rip:', re.I)
_RUN_CACHE: dict = {}


DOWNLOAD_PROGRESS_FILE = "download_progress.json"   # in a task folder while a video downloads: latest percent
_DL_PROGRESS_RE = re.compile(r'^\[progress\] (\d+|-)% (.*)$')   # written by videotools.PROGRESS_OUTPUT


def _download_progress(task_folder: str) -> Optional[dict]:
    """{'pct', 'detail'} of the file downloading now (video tasks), or None when nothing is downloading."""
    try:
        with open(os.path.join(task_folder, DOWNLOAD_PROGRESS_FILE), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _pump_output(stream, logf, events_path: str) -> None:
    """Copy gallery-dl's output into logs.txt and note the time each URL/file/error appeared.
    Download progress lines are kept only when the whole percent changes (yt-dlp reports many times a
    second), and the latest one is saved to DOWNLOAD_PROGRESS_FILE for the Details tab."""
    progress_path = os.path.join(os.path.dirname(events_path), DOWNLOAD_PROGRESS_FILE)
    last_pct = None
    _remove_quietly(progress_path)   # left over if SSR itself was closed mid-download
    with open(events_path, "w", encoding="utf-8") as ev:
        ev.write(json.dumps({"t": round(time.time(), 2), "l": "__start__"}) + "\n")
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            pm = _DL_PROGRESS_RE.match(line)
            if pm and pm.group(1) == "-":   # size unknown, so no percent to track: keep it out of the log
                continue
            if pm:
                pct = int(pm.group(1))
                if pct == last_pct:
                    continue
                last_pct = pct   # also catches the drop back to 0% when the audio part starts after the video
                with open(progress_path, "w", encoding="utf-8") as pf:
                    json.dump({"pct": pct, "detail": pm.group(2)}, pf)
            elif last_pct is not None:   # any other line: that file is done (or failed), so the bar goes away
                last_pct = None
                _remove_quietly(progress_path)
            logf.write(line + "\n")
            logf.flush()
            clean = _ANSI_RE.sub("", line).strip()
            if clean and (_PROGRESS_RE.match(clean) or _PATH_LINE_RE.match(clean) or _EVENT_RE.search(clean)):
                ev.write(json.dumps({"t": round(time.time(), 2), "l": clean}) + "\n")
                ev.flush()
    _remove_quietly(progress_path)   # run over (finished, stopped or killed): no file is downloading


def _remove_quietly(path: str) -> None:
    """Delete a file if it is there."""
    try:
        os.remove(path)
    except OSError:
        pass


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
            "_files": it["files"], "_errors": it["errors"], "_dirs": it["dirs"],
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


# ── Login problems in plain words ───────────────────────────────────────────────
# gallery-dl and yt-dlp report an expired or missing login in technical terms (or as a bare "403 Forbidden").
# These patterns turn the common cases into one plain sentence with what to do. {0} is the site, when known.
_FIX_COOKIES = ("log in to {0} in your browser, then import its cookies again (Config > OAuth > Import cookies "
                "from your browser) or replace this task's cookies.txt")
_LOGIN_PROBLEMS = [
    (re.compile(r"cookies: ([\w.-]+)/\S+ expired at", re.I),
     "Your login for {0} has expired: " + _FIX_COOKIES + "."),
    (re.compile(r"Sign in to confirm you.re not a bot", re.I),
     "The video site wants proof you're not a bot: " + _FIX_COOKIES.format("it") + "."),
    (re.compile(r"Sign in to confirm your age|age.restricted", re.I),
     "This video is age-restricted and needs a logged-in account: " + _FIX_COOKIES.format("the site") + "."),
    (re.compile(r"AuthenticationError|Invalid login credentials", re.I),
     "The site turned down the saved login: check the username and password, or " + _FIX_COOKIES.format("it") + "."),
    (re.compile(r"AuthRequired|AuthorizationError|credentials required|login required|members.only|"
                r"available to this channel's members|registered users", re.I),
     "This needs you to be logged in on the site: " + _FIX_COOKIES.format("it") + "."),
    (re.compile(r"cloudflare", re.I),
     "The site is showing a 'checking your browser' page: open it in your browser first, then import its cookies "
     "(Config > OAuth > Import cookies from your browser)."),
]
_LOGIN_EXPIRING = re.compile(r"cookies: ([\w.-]+)/\S+ will expire in less than (\d+) hour", re.I)


def _login_problem(log_text: str) -> str:
    """A plain sentence for the first login problem in a run's error/warning lines, or ''."""
    lines = [l for l in log_text.splitlines() if re.search(r"\[(error|warning)\]|ERROR:|WARNING:", l)]
    for pattern, message in _LOGIN_PROBLEMS:
        for line in lines:
            m = pattern.search(line)
            if m:
                return message.format(m.group(1) if m.groups() else "the site")
    return ""


def _login_expiring(log_text: str) -> str:
    """A plain warning when gallery-dl says a login cookie expires within a day, or ''."""
    m = _LOGIN_EXPIRING.search(log_text)
    if not m:
        return ""
    return (f"Your login for {m.group(1)} expires within {m.group(2)} hour(s). To keep this task working, "
            + _FIX_COOKIES.format(m.group(1)) + " soon.")


# A site that can't be found or answers with a "no such site / server down" error has often moved address.
_UNREACHABLE = re.compile(r"NameResolutionError|getaddrinfo failed|Failed to resolve|Name or service not known|"
                          r"No address associated|'52[0-3] |'530 |Unsupported URL", re.I)
_HOST_IN_LINE = re.compile(r"https?://(?:www\.)?([\w.-]+)", re.I)


def _site_unreachable(log_text: str) -> str:
    """A plain hint when a failed run couldn't reach its site (it may have moved to a new domain), or ''."""
    for line in log_text.splitlines():
        if re.search(r"\[(error|warning)\]|ERROR:", line) and _UNREACHABLE.search(line):
            host = _HOST_IN_LINE.search(line)
            site = host.group(1) if host else "the site"
            return (f"{site} couldn't be reached. If it's down, try again later. Sites like this often move to a new "
                    "address: if it has, use Tasks > Replace domain to update every task at once.")
    return ""


def _run_galleries(run: dict) -> list:
    """The galleries of a parsed run, one per download folder. A series link downloads many chapters, each in its
    own folder, so it becomes one entry per chapter. A packed chapter (.cbz/.zip) counts as done when its archive
    exists and no pages are left in its folder (gallery-dl packs a chapter only once it is complete), so one failed
    chapter doesn't hold back the others. Each entry has the item keys the after-run steps use: folder, pack,
    status, url, files."""
    out = []
    for it in run.get("items", []):
        dirs = it.get("_dirs") or []
        if len(dirs) <= 1:
            out.append(it)
            continue
        ext = os.path.splitext((it.get("pack") or {}).get("name") or "")[1]   # ".cbz", ".zip" or "" (plain folders)
        for d in dirs:
            files = [f for f in it.get("_files", []) if os.path.dirname(f) == d]
            entry = {"folder": d, "url": it.get("url"), "files": len(files), "status": it.get("status"), "pack": None}
            if ext:
                size = _fsize(d + ext)
                left = any(os.path.splitext(f)[1].lower() in IMAGE_EXTS for f in _listdir(d))
                entry["pack"] = {"name": os.path.basename(d) + ext, "size": size if size >= 0 else None, "exists": size >= 0}
                entry["status"] = "done" if size >= 0 and not left else "failed"
            out.append(entry)
    return out


def _listdir(folder: str) -> list:
    """Names in a folder ([] if it is gone)."""
    try:
        return os.listdir(_long_path(folder))
    except OSError:
        return []
