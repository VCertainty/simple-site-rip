# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Running tasks: the task list, the run queue, schedules, run_task_background (the heart of the
app), start/stop, auto-retry, the stall watchdog, the low-disk guard, moving finished
downloads and the recycle bin. These call each other, so they live together.
"""
import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from croniter import croniter

from .common import (
    APP_NAME, CONFIG_FILE, CONFIG_ROOT, CREATE_NO_WINDOW, KEEP_ARCHIVED_LOGS, OAUTH_SITES, TASKS_ROOT,
    _ANSI_RE, _archived_logs_dir, _cache_has_token, _count_file_lines, _expand_root, _oauth_cache_path,
    _portable_cmd, _tail_lines, ensure_data_dirs, is_valid_slug, log, read_text, write_text)
from .messages import _add_message, _notify
from .logparse import (
    _cleanup_partial, _failed_urls, _fmt_duration, _login_expiring, _login_problem, _long_path, _parse_run,
    _pump_output, _read_last_run, _run_galleries, _save_run_report, _site_unreachable, _split_cmd, _task_destination)
from .library import THUMBS_DIR, THUMBS_KEEP_DAYS, _add_comicinfo, _library_rescan, _library_settings
from .videofiles import _after_video_run
from .videotools import _task_kind, _task_video_options, _video_gdl_args, _video_run_input
from .readingtools import (
    _groups_filter_args, _new_chapters, _new_chapters_text, _reading_options, _reading_run_input, _record_series,
    _series_quiet_months)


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
    next_run = _next_run(schedule) if schedule and croniter.is_valid(schedule) else None
    oauth_site = read_text(p("oauth_site.txt")).strip()
    kind = _task_kind(tf)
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
        "kind": kind, "video": _task_video_options(tf) if kind == "video" else {},
        "reading": _reading_options(tf) if kind == "reading" else {},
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
# Per site: running many tasks against one site at once gets you slowed down or blocked, so by default only 2
# tasks per site run together (the rest wait their turn). Users can raise it up to the overall limit.
_SITE_MAX_FILE = os.path.join(CONFIG_ROOT, "task_site_max.txt")
_SITE_MAX_DEFAULT = 2
_site_running = {}   # site (host name) -> how many of its tasks are running
try:
    _task_site_max = max(1, min(50, int(read_text(_SITE_MAX_FILE).strip() or _SITE_MAX_DEFAULT)))
except ValueError:
    _task_site_max = _SITE_MAX_DEFAULT


def _set_task_site_max(n: int) -> None:
    """Change how many tasks for the same site may run at once (1-50), save it, and wake any waiting task."""
    global _task_site_max
    with _slot_cond:
        _task_site_max = max(1, min(50, int(n)))
        write_text(_SITE_MAX_FILE, str(_task_site_max))
        _slot_cond.notify_all()


def _task_site(task_folder: str) -> str:
    """The site a task downloads from: the host name of its first URL, without 'www.' ('' if none)."""
    for line in read_text(os.path.join(task_folder, "urls.txt")).splitlines():
        line = line.strip()
        if line.startswith(("http://", "https://")):
            host = (urlparse(line).hostname or "").lower()
            return host[4:] if host.startswith("www.") else host
    return ""


def _set_task_max_concurrent(n: int) -> None:
    """Change how many tasks may run at once (1-50), save it, and wake any waiting task."""
    global _task_max_concurrent
    with _slot_cond:
        _task_max_concurrent = max(1, min(50, int(n)))
        write_text(_MAX_FILE, str(_task_max_concurrent))
        _slot_cond.notify_all()


def _acquire_slot(site: str = "") -> None:
    """Block until a run slot is free, overall and for this task's site, then take it. Tasks over either
    limit wait here (shown as 'queued')."""
    global _tasks_running, _tasks_queued
    with _slot_cond:
        _tasks_queued += 1
        while _tasks_running >= _task_max_concurrent or (site and _site_running.get(site, 0) >= _task_site_max):
            _slot_cond.wait()
        _tasks_queued -= 1
        _tasks_running += 1
        if site:
            _site_running[site] = _site_running.get(site, 0) + 1


def _release_slot(site: str = "") -> None:
    """Give a run slot back and let waiting tasks check again."""
    global _tasks_running
    with _slot_cond:
        _tasks_running = max(0, _tasks_running - 1)
        if site:
            _site_running[site] = max(0, _site_running.get(site, 0) - 1)
        # all waiters, not one: the task that can start now may be one for a different site
        _slot_cond.notify_all()


# ── Schedules ───────────────────────────────────────────────────────────────────
_scheduler = BackgroundScheduler(daemon=True)


_DAY_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")   # cron weekday numbers: 0 (and 7) = Sunday


def _cron_trigger(cron: str) -> CronTrigger:
    """A scheduler trigger for a 5-field cron schedule, with weekdays meaning what they mean in cron.

    APScheduler counts weekday numbers from Monday (0 = Monday) but cron counts from Sunday (0 = Sunday), so
    "0 3 * * 0" would run on Mondays. The weekday field is rewritten as day names, which both agree on.
    """
    fields = cron.split()
    days = croniter(cron).expanded[4]
    if days != ["*"]:
        fields[4] = ",".join(_DAY_NAMES[d % 7] for d in days)
    return CronTrigger.from_crontab(" ".join(fields))


def _next_run(cron: str, after: Optional[dt.datetime] = None) -> Optional[str]:
    """When a cron schedule runs next after `after` (default: now), as ISO text (None if it can't be worked out).

    day_or=False: when both day-of-month and weekday are set ("1-7 * sun" = the first Sunday of the month),
    APScheduler needs both to match, while croniter's default is either. This keeps the shown time in step.
    """
    try:
        return croniter(cron, after or dt.datetime.now(), day_or=False).get_next(dt.datetime).isoformat(timespec="seconds")
    except (ValueError, KeyError):   # croniter errors are ValueErrors
        return None


def _reschedule_task(slug: str, cron: str) -> None:
    """Add or replace a task's cron schedule in the background scheduler."""
    try:
        _scheduler.add_job(_scheduled_run, _cron_trigger(cron), args=[slug], id=f"task:{slug}",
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
    marker = os.path.join(TASKS_ROOT, slug, "scheduled")   # tells the run it was not started by hand
    write_text(marker, "")
    ok, msg = _start_task(slug)
    if not ok:
        try:
            os.remove(marker)
        except OSError:
            pass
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
    scheduled = os.path.exists(p("scheduled"))   # started by its schedule (quiet series may be skipped)
    try:
        os.remove(p("scheduled"))
    except OSError:
        pass
    site = _task_site(task_folder)
    _acquire_slot(site)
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
            # gallery-dl's info.json holds the details for ComicInfo.xml and the series name for chapter files.
            lib_settings = _library_settings()
            if ((lib_settings.get("comicinfo") or lib_settings.get("series_names")) and ({"--cbz", "--zip"} & set(parts))
                    and "--write-info-json" not in parts):
                parts.insert(1 if "gallery_dl" not in parts[:3] else parts.index("gallery_dl") + 1, "--write-info-json")
            if _task_kind(task_folder) == "video":   # send the links to yt-dlp with this task's video options
                parts += _video_gdl_args(task_folder)
                # Each playlist link gets its own folder: swap the URL list for one with per-link folders.
                for i, part in enumerate(parts):
                    if part in ("-i", "--input-file") and i + 1 < len(parts):
                        parts[i + 1] = _video_run_input(task_folder, parts[i + 1])
                    elif part.startswith("--input-file="):
                        parts[i] = "--input-file=" + _video_run_input(task_folder, part.split("=", 1)[1])
            elif _task_kind(task_folder) == "reading":
                parts += _groups_filter_args(_reading_options(task_folder))   # one version per chapter
                months = _series_quiet_months()
                if scheduled and not input_file and months:   # skip series with no new chapter for months
                    for i, part in enumerate(parts):
                        if part in ("-i", "--input-file") and i + 1 < len(parts):
                            parts[i + 1], skipped = _reading_run_input(task_folder, parts[i + 1], months)
                        elif part.startswith("--input-file="):
                            new_file, skipped = _reading_run_input(task_folder, part.split("=", 1)[1], months)
                            parts[i] = "--input-file=" + new_file
                        else:
                            continue
                        if skipped:
                            retry_note += (f"{APP_NAME}: skipped {skipped} series with no new chapter for {months}+ "
                                           "months (a run started by hand checks them all)\n")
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
        # An expired or missing login, in plain words (also checked when the run "succeeded" with some failures)
        run_log = "" if was_stopped else _read_last_run(task_folder, tail_bytes=512 * 1024)
        login = _login_problem(run_log)
        if not success and not was_stopped:
            Path(p("error")).touch()
            errors = f"Timed out after {timeout}s." if timed_out else _errors_from_log(logs_path)
            write_text(p("last_error.txt"), (login + "\n\n" if login else "") + errors)
        _record_run(task_folder, success, duration, was_stopped)
        try:
            _save_run_report(task_folder, {"exit_code": returncode, "stopped_by_user": was_stopped and not stop_reason,
                                           "stop_reason": stop_reason, "retry": bool(input_file)})
        except Exception:
            log.warning("Could not save run report for %s", task_folder, exc_info=True)
        name = read_text(p("name.txt")).strip() or os.path.basename(task_folder)
        reading = _task_kind(task_folder) == "reading"
        new_text = ""
        if reading and not was_stopped:
            try:
                run = _parse_run(task_folder)
                _record_series(task_folder, run)      # for skipping quiet series and "fetch missing chapters"
                new_text = _new_chapters_text(_new_chapters(run))
            except Exception:
                log.warning("Series bookkeeping failed for %s", task_folder, exc_info=True)
        moved = "" if login or success or was_stopped else _site_unreachable(run_log)
        if moved:
            write_text(p("last_error.txt"), moved + "\n\n" + read_text(p("last_error.txt")))
            _add_message("warn", f"Site unreachable: {name}", moved, slug=os.path.basename(task_folder))
        expiring = "" if login else _login_expiring(run_log)
        if login or expiring:
            _add_message("warn", f"{'Login needed' if login else 'Login expiring soon'}: {name}", login or expiring,
                         slug=os.path.basename(task_folder))
        if success:
            done = f"{name} finished in {_fmt_duration(duration)}."
            _notify("finish", f"Finished: {name}", f"{done} New: {new_text}" if new_text else done,
                    slug=os.path.basename(task_folder))
        elif not was_stopped:
            _notify("fail", f"Failed: {name}", f"{name}: {login}" if login else
                    f"{name} ended with an error after {_fmt_duration(duration)}. Open {APP_NAME} to see the log.",
                    slug=os.path.basename(task_folder))
        ran_to_end = not was_stopped
        if success:
            try:
                os.remove(p("stall_count.txt"))
            except OSError:
                pass
        renamed = {}
        try:
            direction = _reading_options(task_folder)["direction"] if reading else ""
            renamed = _add_comicinfo(task_folder, direction)   # also gives chapters their series name
        except Exception:
            log.warning("ComicInfo step failed for %s", task_folder, exc_info=True)
        if not was_stopped:
            _move_finished(task_folder, renamed)
            if _task_kind(task_folder) == "reading":   # only reading tasks feed the comic reader
                _library_rescan()
        if _task_kind(task_folder) == "video":   # also after a stop: tidy and list what did download
            _after_video_run(task_folder, _task_destination(read_text(p("command.txt")) or ""))
        _maybe_auto_retry(task_folder, input_file, was_stopped)
    except Exception as exc:
        log.exception("Task run failed: %s", task_folder)
        with open(logs_path, "a", encoding="utf-8") as f:
            f.write(f"\nERROR while running task: {exc}\n")
        Path(p("error")).touch()
        write_text(p("last_error.txt"), str(exc))
    finally:
        _release_slot(site)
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


# ── Task form (what the New task / Edit forms show) ───────────────────────────
TASK_FORM_FILE = os.path.join(CONFIG_ROOT, "task_form.json")
_TASK_FORM_DEFAULTS = {"show_gdl_options": False}   # the "gallery-dl options" tick boxes, hidden unless turned on


def _task_form_settings() -> dict:
    """Task form settings from config/task_form.json merged over the defaults (show_gdl_options)."""
    s = dict(_TASK_FORM_DEFAULTS)
    try:
        s.update(json.loads(read_text(TASK_FORM_FILE) or "{}"))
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
def _moved_path(src: str, download_root: str) -> str:
    """Where a finished item goes inside the "move to" folder, as a path relative to it.

    Chapters of a series (<site>/<series>/<chapter>) keep their site and series folders, so a reader groups them
    and two series' "c001" files can't clash. Single galleries (<site>/<gallery>) land loose in the top
    folder, as they always have (Organise & tag picks up new arrivals there).
    """
    try:
        rel = os.path.normpath(os.path.relpath(src, download_root))
    except ValueError:   # a different drive than the download folder
        return os.path.basename(src)
    parts = rel.split(os.sep)
    return rel if len(parts) >= 3 and parts[0] != ".." else os.path.basename(src)


def _move_finished(task_folder: str, renamed: Optional[dict] = None) -> None:
    """After a run: move this run's completed galleries (packed file or folder) to the task's 'move to' folder.
    renamed: {old path: new path} for files the ComicInfo step renamed (chapters given their series name)."""
    target = _expand_root(read_text(os.path.join(task_folder, "move_to.txt")).strip())
    if not target:
        return
    run = _parse_run(task_folder)
    if not run:
        return
    renamed = renamed or {}
    download_root = _task_destination(read_text(os.path.join(task_folder, "command.txt")) or "")
    moved, problems = 0, []
    for it in _run_galleries(run):   # one entry per chapter folder for a series link
        if not it.get("folder"):
            continue
        pack = it.get("pack") or {}
        packed = os.path.join(os.path.dirname(it["folder"]), pack["name"]) if pack.get("name") else ""
        # A chapter the ComicInfo step just renamed is finished, though its old archive name is gone now.
        if it.get("status") != "done" and packed not in renamed:
            continue
        if packed in renamed:
            src = renamed[packed]
        else:
            src = packed if pack.get("exists") else it["folder"]
        if not os.path.exists(src):
            continue
        dest = os.path.join(target, _moved_path(src, download_root))
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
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
LOW_DISK_FILE = os.path.join(CONFIG_ROOT, "low_disk_gb.txt")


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
            log.warning("Low disk: stopped and paused %s (%s)", slug, low)
    if stopped:
        _invalidate_task_cache()
        _notify("lowdisk", f"{APP_NAME}: disk nearly full",
                f"Stopped and paused {len(stopped)} task(s): {', '.join(stopped[:10])}. Free up space, then unpause them.")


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


# ── Debug log per run + troubleshooting bundle (Details > Tools > Download Logs) ──
DEBUG_LOGS_KEEP = 3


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
