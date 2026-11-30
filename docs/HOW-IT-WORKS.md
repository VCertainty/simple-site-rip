# How it works (for developers)

A guide to reading and changing the code. You only need basic Python and HTML to follow it.

## Start here

Simple Site Rip is a small **Flask** web app that runs **gallery-dl** for you. The logic is in the package
**`app/ssr/`**, one module per area, and every function has a short docstring saying what it does.

New to some of the words? See [Words used in this guide](#words-used-in-this-guide).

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
About 55 tests, about 3 seconds, no internet needed. They run against a temporary folder, so they never touch
your tasks or settings. What they cover:

| File | Checks |
|---|---|
| `tests/test_helpers.py` | folder names, command-line flags, portable paths, safe UI values |
| `tests/test_comicinfo.py` | building, reading and replacing `ComicInfo.xml` inside a `.cbz` (pages untouched) |
| `tests/test_organise.py` | Organise & tag: which files it touches, tags, age rating, artist folders (the site lookup is faked) |
| `tests/test_tasks.py` | reading a task folder, progress and failed URLs from a log, when a task refuses to start |
| `tests/test_web.py` | pages load, the licence viewer can't read other files, password sign-in |
| `tests/test_series_names.py` | chapter files named after their series, ComicInfo series/number, "move to" keeping series folders |
| `tests/test_task_form.py` | cron weekdays and monthly schedules, the new-task command, the gallery-dl options switch, Quick Download page names |

When you fix a bug, add a test that fails without the fix. `test_files_from_other_sites_are_left_alone`
is an example.

## Words used in this guide
| Word | Meaning |
|---|---|
| **gallery-dl** | the command-line downloader that does all the real work. This app saves its commands, runs them and reads their output |
| **task** | a saved job: a list of URLs plus a gallery-dl command, kept as a folder (see [A task on disk](#a-task-on-disk)) |
| **slug** | a task's folder name: its display name made safe for folders and URLs (`My Task!` -> `my-task`, see `slugify`) |
| **Flask** | the Python web framework: a function marked `@app.route("/path")` answers that web address |
| **Jinja** | the template language for the HTML pages in `app/templates/` (`{{ value }}`, `{% if %}`) |
| **waitress** | the web server that `start.py` runs the Flask app in |
| **APScheduler** | the library that runs functions on a timer in the background (schedules, guards, clean-up) |
| **cron** | the 5-part schedule text used for tasks: minute, hour, day of month, month, day of week. `0 4 * * sun` = 4:00 am every Sunday, `0 15 1-7 * sun` = the first Sunday of each month at 15:00, `*/30 * * * *` = every 30 minutes. The task form's Time / Days / Repeat boxes write it for you |
| **CSRF token** | a random value every form and POST must send back. It stops another website from pressing this app's buttons in your browser |
| **cookies / Netscape cookies.txt** | your login for a site, exported from a browser. `cookies.txt` is the plain-text format browsers and gallery-dl share |
| **OAuth** | signing in on the site's own page and giving gallery-dl a token, instead of giving it your password or cookies |
| **download archive** | gallery-dl's small database (`archive.sqlite`) of files it already has, so a re-run skips them |
| **info.json** | a file of gallery details (title, artist, tags) that gallery-dl writes with `--write-info-json` |
| **.cbz** | a comic: a plain .zip of images. **ComicInfo.xml** inside it holds the title, artist and tags that comic readers show |
| **extractor** | gallery-dl's code for one website. Custom ones go in `config/extractors/` |
| **.jsonl** | "JSON lines": one JSON record per line, so new records can be added without rewriting the file |
| **`%APPDIR%`** | a placeholder saved in task commands instead of the app's folder, so the whole folder can move to another drive or PC |
| **portable** | everything (Python, settings, tasks, caches) stays inside one folder; nothing is installed into Windows |
| **directory junction** | a Windows folder shortcut that programs follow as if it were the real folder |
| **SHA-256** | a fingerprint of a file, used to check a download wasn't damaged or swapped |
| **Kavita** | a separate, optional comic-reader web app that this app can install and start |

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
  | `cmdpresets.js` | the 5 "Common options" and the "Advanced options" under the Command box, with recommendations per site |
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
| `library.py` | `ComicInfo.xml` inside each `.cbz`, chapter files named after their series (`_rename_chapter`), cover thumbnails, Kavita rescans, and **Organise & tag** (full tags from the source site, artist sub-folders, optional age rating) |
| `kavita.py` | one-click install, start/stop and API calls for the optional comic reader |
| `engine.py` | the task list (`_task_info`, `load_tasks`), run slots, cron schedules (`_cron_trigger`, `_next_run`), log rotation, **`run_task_background`** (the heart of the app), `_start_task` / `_stop_task`, auto-retry, the stall watchdog, the low-disk guard, "When finished, move to", keep-awake, the recycle bin. These all call each other, so they live together |
| `troubleshoot.py` | the "Download Logs" troubleshooting .zip (logins removed) |
| `web.py` | the Flask `app`, CSRF, the optional password (`_require_password`, `/login`), Config > UI look (`_ui_css`, with only safe values allowed by `_ui_clean`) |
| `startup.py` | `_startup()`: clears old locks and registers every background job; "Start with Windows" |
| `routes_tasks.py` | Tasks and Today pages, task buttons, bulk actions, logs, run timeline and reports, the bell API |
| `routes_quick.py` | Quick Download (`_quick_command`: the archive, and page names for series chapters) |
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
   - adds `ComicInfo.xml` and a cover thumbnail to each new archive, and renames chapters of a series to
     `<series> c001.cbz` (`_add_comicinfo()`, which returns what it renamed);
   - moves finished items, if "When finished, move to" is set. Chapters keep their `<site>/<series>/` folders
     (`_moved_path()`);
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
| `task_form.json` | `show_gdl_options`: show the gallery-dl tick boxes on the task forms (off by default) |
| `notify.json` | ntfy / Discord addresses and events |
| `messages.json` | the bell |
| `library.json` | ComicInfo, `series_names` (name chapter files after their series), Kavita, comics folder, and Organise & tag options such as `organise_sources` and `organise_age_rating` |
| `organise_state.json` | when Organise & tag last ran, and lookups to retry later |
| `ui.json`, `ui-background.*`, `ui-panel.*` | Config > UI look and pictures |
| `site_kinds.json` | which sites are galleries vs. series (for the Common / Advanced options) |
| `quick/` | Quick Download's log and download archive |
| `oauth_cache/`, `extractors/` | OAuth logins; custom gallery-dl site modules |

## Reading library
- **ComicInfo.xml**: each new `.cbz`/`.zip` gets one, built from the `info.json` that gallery-dl writes.
  `--write-info-json` is added automatically for `--cbz`/`--zip` tasks. Comic readers such as Kavita read it.
  For a chapter it includes the series and chapter number.
- **Series names** (`series_names`, on by default): a chapter's archive is renamed from `c001.cbz` to
  `Series Name c001.cbz`, using the series name in that chapter's own `info.json`, so a task with several
  series names each file correctly. It never overwrites a file. "When finished, move to" keeps chapters in
  their `<site>/<series>/` folders (`_moved_path` in `engine.py`).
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

## Common changes (recipes)
Copy an existing example each time. The code is deliberately repetitive, so there's almost always one to copy.

**Add a setting** (example: the stall watchdog, `watchdog.json`)
1. *Store it:* a defaults dict plus a `_..._settings()` helper that reads `config/<name>.json` over those
   defaults. Copy `_WATCHDOG_DEFAULTS` and `_watchdog_settings()` in `engine.py`.
2. *Show it:* `config_page()` in `routes_config.py` passes values into `render_template("config.html", ...)`.
   Add your value there, then add the input to the right tab of `templates/config.html`, inside a form with a
   hidden `<input name="action" value="...">`. The CSRF token is added to forms for you (`common.js`).
3. *Save it:* add an `elif action == "...":` branch to the POST part of `config_page()`. Clamp numbers to a
   sensible range like the branches around it, then `write_text(FILE, json.dumps(...))`.
4. Add a hover tip in `static/help.js`, and a test in `tests/`.

**Add a page or API**
- Put the function in the matching `routes_*.py` module, with `@app.route("/your/path")` above it.
  Return `render_template("your.html", ...)` for a page (extend `base.html`) or `jsonify({...})` for data.
- A brand-new module (say `routes_stats.py`) must be imported in `app/app.py`, or its pages won't exist.
  `routes_quick.py` is the smallest one to copy.
- Use POST for anything that changes something; the CSRF check then applies automatically.

**Add a background job**
- Write the function in the module it belongs to, then register it in `_startup()` (`startup.py`):
  `_scheduler.add_job(your_function, "interval", minutes=10, id="your_job", replace_existing=True)`.
- Catch and log errors inside the job (see the `try` / `except Exception` in `_organise_library`, `library.py`). An exception there only reaches the log,
  so nobody would see it. `_add_message()` puts a problem in the bell.

**Use another downloader instead of gallery-dl**
- A task's command is just text in `command.txt`. `run_task_background()` (`engine.py`) runs it and streams
  the output, so any command-line program works. Progress and the run timeline come from reading
  gallery-dl's output in `logparse.py` (`_EVENT_RE`, `_parse_run`): that's the part you'd rewrite.

**Rename or rebrand it**
- The name is `APP_NAME` in `common.py`, used on the pages, in logs and in notifications. The version is
  `APP_VERSION` next to it.
- The default port 8088 is in `start.py` (or put a number in `config/port.txt`).
- The logo and icons are `static/logo.svg` and `static/icon-*.png`; the name used when installed to a phone's
  home screen is in `static/manifest.json`.
- Keep `LICENSE`, `LICENSES/` and `THIRD-PARTY-NOTICES.txt` with any copy (see the README's licence section).

## Windows-only parts (for Linux or macOS)
The app is written for Windows, but most of it is plain Python. Windows-only calls are guarded with
`if os.name == "nt"`, so they are skipped elsewhere rather than crashing. What you'd need to change or replace:

| Part | Where | On Linux / macOS |
|---|---|---|
| First-start set-up and launcher | `setup/setup.ps1`, `Start Simple Site Rip.bat` | install `requirements.txt` yourself (Python 3.12+), then `python start.py` |
| Stopping a run | `taskkill` in `engine.py` (`_stop_task`) and `routes_quick.py` | only the main process is ended; to end its child processes too, start it in its own process group and kill the group |
| Hidden console windows | `CREATE_NO_WINDOW` in `common.py` | not needed (it's 0 there) |
| Keep the PC awake | `_keep_awake` in `engine.py` (`SetThreadExecutionState`) | does nothing; use `systemd-inhibit` or `caffeinate` |
| Start with Windows | `startup.py` (a `.cmd` in the Startup folder) | hidden on the page; use a systemd service, cron `@reboot` or a launchd agent |
| Very long paths | `_long_path` in `logparse.py` (the `\\?\` prefix) | not needed |
| Import cookies from a browser | the `_BROWSERS` profile paths in `routes_logins.py` (`%LOCALAPPDATA%`) | change the paths (for example `~/.config/google-chrome`) |
| Kavita install | `kavita.py`: downloads `kavita-win-x64`, checks it with PowerShell, links folders with `mklink /J` | pick the Linux/macOS download, check it with `hashlib`, use a symlink, or run Kavita yourself and enter its URL and API key |
| Release build | `tools/make-release.py` (Windows portable Python) | not needed; run from source |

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
