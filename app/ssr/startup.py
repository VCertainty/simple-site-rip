# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Start-up: clears what the last session left behind and registers every background job.
Also 'Start with Windows'.
"""
import datetime as dt
import glob
import os

from apscheduler.triggers.cron import CronTrigger

from .common import APP_NAME, APP_ROOT, APP_VERSION, TASKS_ROOT, ensure_data_dirs, log, write_text
from .library import _organise_auto_full, _organise_auto_quick
from .kavita import _kavita_on_startup
from .engine import (
    _keep_awake, _load_schedules, _low_disk_guard, _purge_trash, _resume_interrupted, _scheduler,
    _stall_guard, _watchdog_settings, load_tasks)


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
