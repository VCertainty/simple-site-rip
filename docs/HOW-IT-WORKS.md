# How it works (for developers)

A guide to reading and changing the code. You only need basic Python and HTML to follow it.

## Start here

Simple Site Rip is a small **Flask** web app that runs **gallery-dl** for you. The logic is in the package
**`app/ssr/`**, one module per area, and every function has a short docstring saying what it does.

A good reading order:
1. This page, top to bottom (about 10 minutes).
2. The [map of the code](#map-of-the-code) below. Each module starts with a docstring saying what's in it,
   and inside a module the `# ──` headings mark each feature.
3. Then follow one task run: `_start_task()` -> `run_task_background()` (both in `engine.py`) ->
   `_parse_run()` (`logparse.py`).

### Run it from the source code
```
python -m pip install -r requirements.txt     # Python 3.12 or newer
python start.py                               # opens http://127.0.0.1:8088
```
`start.py` keeps everything (config, tasks, downloads, caches) inside the folder it lives in.
Stop it with Ctrl+C. To change the port, put a number in `config/port.txt`.

### Run the tests
```
python -m pip install -r requirements-dev.txt
python -m pytest
```
About 40 tests, about 3 seconds, no internet needed. They run against a temporary folder, so they never touch
your tasks or settings. What they cover:

| File | Checks |
|---|---|
| `tests/test_helpers.py` | folder names, command-line flags, portable paths, safe UI values |
| `tests/test_comicinfo.py` | building, reading and replacing `ComicInfo.xml` inside a `.cbz` (pages untouched) |
| `tests/test_organise.py` | Organise & tag: which files it touches, tags, age rating, artist folders (the site lookup is faked) |
| `tests/test_tasks.py` | reading a task folder, progress and failed URLs from a log, when a task refuses to start |
| `tests/test_web.py` | pages load, the licence viewer can't read other files, password sign-in |

When you fix a bug, add a test that fails without the fix. `test_files_from_other_sites_are_left_alone`
is an example.

## Pieces
- **`start.py`** sets environment variables so everything stays inside the folder (`CONFIG_DIR`, `TASKS_DIR`,
  `DOWNLOADS_DIR`, caches). It also writes a first config, rewrites stored paths for the current location,
  updates gallery-dl / yt-dlp when online, then serves the app with **waitress** on `127.0.0.1:<port>`.
- **`app/app.py`** is the entry point (a few lines): it builds the app from `app/ssr/`, registers the pages
  and starts the background jobs. `start.py` does `from app import app`.
- **`app/ssr/`** is the server itself: pages, the task runner, schedules, the reading library and settings.
- **`app/templates/`** holds the Jinja pages:
  - `base.html`: the top bar, bell and theme; every page extends it.
  - `tasks.html`: the main Tasks page.
  - `quick.html`: Quick Download.
  - `today.html`: the Today page.
  - `config.html`: every Config tab.
  - `login.html`: the sign-in page, used only when a password is set.
  - `_cookie_import.html`: a reusable partial for importing cookies.
- **`app/static/`** holds the browser side. It uses plain JavaScript with no build step, and works offline.

  | File | Does |
  |---|---|
  | `tasks.js` | Tasks page: list, details, logs, stats, editing |
  | `mobile.js` | phone layout: list/task screens, swipe actions, pull to refresh |
  | `config.js`, `config-editor.js` | Config tabs, tool/config updates, OAuth; the JSON editor (CodeMirror) |
  | `forms.js` | keeps unsaved form entries as drafts in the browser, plus the Reset buttons |
  | `help.js` | the hover tip on every button (a list of `[selector, …, text]` entries) |
  | `cmdpresets.js` | "Common options" under the Command box, with recommendations per site |
  | `notify.js` | the bell and the warning bar |
  | `common.js` | theme switch, toasts, CSRF token on forms |
  | `app.css`, `ux.css` | styles; `vendor/` holds Bootstrap and a local CodeMirror bundle (no CDN) |
- **`tools/`**: building a release (`make-release.py`, `collect-licenses.py`) and the licence texts of bundled
  browser libraries (`vendor-licenses/`).
- **`setup/setup.ps1`**: the first-start set-up that downloads the portable Python.

## Map of the code
Modules only import from modules above them in this table, so there are no import loops. Line numbers
change, so search for the `# ──` heading text inside a module.

| Module (`app/ssr/`) | What's there |
|---|---|
| `common.py` | paths and constants, `read_text` / `write_text`, folder names (`slugify`), `%APPDIR%` portable paths, where each OAuth site's login cache lives |
| `messages.py` | the bell (`_add_message`) and phone notifications (ntfy / Discord, `_notify`) |
| `logparse.py` | command-line flag helpers, progress, failed URLs, cleaning up after Stop; **`_parse_run`**: the log becomes the per-gallery timeline (Details and Stats tabs); newest downloaded files |
| `library.py` | `ComicInfo.xml` inside each `.cbz`, cover thumbnails, Kavita rescans, and **Organise & tag** (full tags from the source site, artist sub-folders, optional age rating) |
| `kavita.py` | one-click install, start/stop and API calls for the optional comic reader |
| `engine.py` | the task list (`_task_info`, `load_tasks`), run slots, cron schedules, log rotation, **`run_task_background`** (the heart of the app), `_start_task` / `_stop_task`, auto-retry, the stall watchdog, the low-disk guard, "When finished, move to", keep-awake, the recycle bin. These all call each other, so they live together |
| `troubleshoot.py` | the "Download Logs" troubleshooting .zip (logins removed) |
| `web.py` | the Flask `app`, CSRF, the optional password (`_require_password`, `/login`), Config > UI look (`_ui_css`, with only safe values allowed by `_ui_clean`) |
| `startup.py` | `_startup()`: clears old locks and registers every background job; "Start with Windows" |
| `routes_tasks.py` | Tasks and Today pages, task buttons, bulk actions, logs, run timeline and reports, the bell API |
| `routes_quick.py` | Quick Download |
| `routes_logins.py` | importing cookies from Chrome/Edge/Opera/Firefox profiles; OAuth sign-in |
| `routes_config.py` | the Config page (every tab, About and licence texts), tool/config updates, backup/restore |

Two rules keep the split working:
- `engine.py` changes three counters while running (`_task_max_concurrent`, `_tasks_running`,
  `_tasks_queued`). Other modules read them as `engine._tasks_running` etc., never `from .engine import ...`,
  which would copy the value once and never see it change.
- The route modules all add pages to the one `app` from `web.py`, so `url_for("tasks")` etc. keep their plain
  names. A new route module must be imported in `app/app.py` to be registered.

## A task on disk
There's no database: each task is a folder of small files, so you can read or fix one with a text editor.
```
tasks/<slug>/
  name.txt            display name
  urls.txt            input URLs (one per line);  urls_source.txt  where they came from
  command.txt         gallery-dl command; paths inside the app folder are stored as %APPDIR%
  cron.txt            schedule (optional);  paused  (present = paused);  timeout.txt (seconds, optional)
  cookies.txt         Netscape cookies (optional);  oauth_site.txt (optional)
  archive.sqlite      gallery-dl download archive (if --download-archive)
  logs.txt            current run;  logs_archive/  previous runs (+ debug/ DEBUG logs)
  run_events.jsonl    timestamped events of the current run (URL / file / error lines)
  run_history.jsonl   one line per run;  runs/run-*.json  detailed run reports (last 20)
  lock, pid           while running;  error, last_error.txt  after a failed run
  archived            present = archived (hidden from All, schedule skipped)
  move_to.txt         "When finished, move to" folder (optional)
  retry_urls.txt      links for Retry failed / auto-retry;  auto_retry_count.txt, stall_count.txt  counters
```
A file whose name has no extension (`lock`, `paused`, `archived`, `error`) is an on/off switch: if it exists,
the switch is on.

## A run, step by step
1. `_start_task()` creates `lock`. It does this atomically, so a double click can't start two runs. It then
   starts `run_task_background()` in a thread, which waits for a free slot (`task_concurrent_max`).
2. The command is expanded (`%APPDIR%`, `python -m gallery_dl`, shared OAuth cache), and a small extra config
   adds a timestamped DEBUG log file. `_pump_output()` copies gallery-dl's output into `logs.txt` and
   `run_events.jsonl`.
3. When gallery-dl exits, the app records the result line, the error file, the run history and the run report.
   It also:
   - adds `ComicInfo.xml` and a cover thumbnail to each new archive;
   - moves finished items, if "When finished, move to" is set;
   - asks Kavita to rescan, and plans an auto-retry if URLs failed;
   - posts messages and notifications.

   After a Stop, a half-written ZIP/CBZ gallery is removed first.
4. `_parse_run()` turns the log and events into the per-gallery timeline used by the Details and Stats tabs.
   The result is cached until the log changes.

## Background jobs (APScheduler, registered in `_startup()`)
| Job | How often | Function |
|---|---|---|
| Task schedules | each task's cron | `_scheduled_run` |
| Low-disk guard | 60 s | `_low_disk_guard` |
| Stalled-task guard | 60 s | `_stall_guard` |
| Keep the PC awake while running | 30 s | `_keep_awake` |
| Organise & tag: new files / everything | 10 min / Sundays 4 am | `_organise_auto_quick` / `_organise_auto_full` |
| Recycle bin + old covers clean-up | 6 h | `_purge_trash` |
| One-off: auto-retry, stall restart, resume after restart | as needed | `_auto_retry_run`, `_start_task`, `_resume_interrupted` |

## Settings files (`config/`)
| File | Holds |
|---|---|
| `gallery-dl.conf` | gallery-dl's own settings (edited on Config > Config) |
| `port.txt` | web port (optional) |
| `password.txt` | password hash (only when set) |
| `.secret_key` | signs the sign-in cookie (made automatically) |
| `task_concurrent_max.txt`, `low_disk_gb.txt` | run limit, free-space limit |
| `auto_retry.json`, `watchdog.json` | retry and stall/resume settings |
| `notify.json` | ntfy / Discord addresses and events |
| `messages.json` | the bell |
| `library.json` | ComicInfo, Kavita, comics folder, and Organise & tag options such as `organise_sources` and `organise_age_rating` |
| `organise_state.json` | when Organise & tag last ran, and lookups to retry later |
| `ui.json`, `ui-background.*`, `ui-panel.*` | Config > UI look and pictures |
| `site_kinds.json` | which sites are galleries vs. series (for the Common options) |
| `oauth_cache/`, `extractors/` | OAuth logins; custom gallery-dl site modules |

## Reading library
- **ComicInfo.xml**: each new `.cbz`/`.zip` gets one, built from the `info.json` that gallery-dl writes.
  `--write-info-json` is added automatically for `--cbz`/`--zip` tasks. Comic readers such as Kavita read it.
- **Organise & tag** (`_organise_library`) looks up each gallery's details on its source site, using gallery-dl
  with no download. It rewrites the ComicInfo, which can include an age rating, and moves the file into an
  artist folder.
  - It only handles sites listed in `library.json` under `organise_sources`, and leaves every other file
    alone, for example chapters of a series.
  - Site addresses are never written in the code; they come from that setting.
- **Kavita** (optional) lives in `kavita/`, an unmodified official Windows release, SHA-256 checked against
  the digest GitHub publishes.
  - The first install sets a free port and `127.0.0.1`, creates the admin account and a library on
    `library/`, and saves the API key in `library.json`.
  - A comics folder outside `library/` is linked in with a directory junction.
  - Start/Stop only touch the process whose path is this folder's `Kavita.exe`.

## HTTP endpoints (all on this PC only)
| Path | Purpose |
|---|---|
| `GET /tasks`, `POST /tasks` | Tasks page; create or edit a task |
| `POST /tasks/<slug>/action` | run, stop, pause, retry_failed, add_urls, duplicate, delete, clear_logs |
| `POST /tasks/bulk` | run, stop, pause, unpause, archive, unarchive, delete for several tasks |
| `GET /api/tasks`, `/api/queue`, `/api/disk` | status for the live page |
| `POST /api/tasks/<slug>/archive` | archive / unarchive one task |
| `GET /tasks/<slug>/run`, `/run/item/<i>`, `/runs`, `/runs/<id>` | run timeline and saved reports |
| `GET /tasks/<slug>/logs[?tail=N]`, `/logs/stream` (live), `/logs/download[?plain=1]`, `/logs/archived…` | logs |
| `GET /tasks/<slug>/urls`, `/history`, `/recent`, `/media/<file>` | task details and previews |
| `GET /today`, `/thumbs/<name>` | Today page and its covers |
| `GET/POST /quick`, `/quick/log`, `/quick/stop`, `/quick/clear`, `/quick/recent` | Quick Download |
| `GET/POST /config`, `/api/tools/*`, `/api/config/*`, `/config/backup`, `/config/restore` | settings |
| `GET /api/library/organise/status`, `/api/kavita/status` | reading library progress |
| `GET /api/messages`, `POST /api/messages/archive` | the bell |
| `/api/oauth/*`, `/api/browser-cookies/*` | logins |
| `GET /about/licence/<name>` | licence texts on the About tab |
| `GET/POST /login`, `POST /logout` | only used when a password is set |
| `GET /healthz` | "is it running?" (no password needed) |

All POSTs need the CSRF token: it's in `<meta name="csrf-token">`, and JSON calls send it as `X-CSRFToken`.

## Conventions
- **Small files over a database:** task state is a folder of plain files, and settings are small JSON files
  merged over defaults (the `_..._settings()` helpers).
- **Tell the user, don't crash:**
  - Background jobs log problems and post them to the bell with `_add_message()`.
  - A broad `except Exception` there is deliberate: one bad file must not stop a whole run.
  - Elsewhere, catch only the specific error you expect.
- **Nothing leaves the PC unless the user asks:** the server listens on `127.0.0.1`, and only downloads,
  update checks, Kavita installs and notifications go online.
- **No site names in the code:** site-specific values belong in the user's config. The release build
  refuses to package the app if certain names appear in its files.
- **Every function gets a docstring**, a one-line summary of what it does. Add a comment where the *why*
  isn't obvious.

## Building a release
```
python\python.exe tools\make-release.py --version X.Y.Z --forbid <words that must not appear anywhere> \
    --forbid-own <words that must not appear in this project's own files> \
    --allow-own "<word>=<file>,<folder/>"      # a forbidden word allowed only in these places (e.g. credits)
```
The build:
1. downloads and verifies the portable Python;
2. installs `requirements.txt` without bytecode caches;
3. removes launcher .exe files, because they embed the build path;
4. writes `LICENSES/` and `THIRD-PARTY-NOTICES.txt` (`tools/collect-licenses.py`);
5. scans every file for forbidden words, then zips it.
