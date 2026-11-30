# How it works (for developers)

## Pieces
- **`start.py`** - sets environment variables so everything stays inside the folder (`CONFIG_DIR`, `TASKS_DIR`,
  `DOWNLOADS_DIR`, caches), writes a first config, rewrites stored paths for the current location, updates
  gallery-dl / yt-dlp when online, then serves the Flask app with **waitress** on `127.0.0.1:<port>`.
- **`app/app.py`** - the Flask application (single module). Sections: file helpers · task list · concurrency queue ·
  schedules (APScheduler cron jobs) · task runner · task helpers (progress, failed URLs, partial cleanup, low-disk
  guard, notifications, start/stop) · run tracking · troubleshooting bundle · browser-cookie import · routes.
- **`app/templates`** - Jinja pages (`tasks.html`, `quick.html`, `config.html`, `base.html`).
- **`app/static`** - `tasks.js` (Tasks page), `config.js` + `config-editor.js` (Config page), `forms.js` (drafts + Reset),
  `help.js` (hover tips), `cmdpresets.js` (Common options), `common.js`, `app.css` + `ux.css`, `vendor/`
  (Bootstrap, a local CodeMirror bundle - no CDN, works offline).

## A task on disk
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

## A run
1. `_start_task()` creates `lock` and starts `run_task_background()` in a thread; it waits for a slot
   (`task_concurrent_max`).
2. The command is expanded (`%APPDIR%`, `python -m gallery_dl`, shared OAuth cache) and a small extra config adds a
   timestamped DEBUG log file. gallery-dl's output is piped through `_pump_output()` into `logs.txt` and
   `run_events.jsonl`.
3. On exit: Stop clean-up of half-written ZIP/CBZ galleries, result line, error file, run history, run report,
   `ComicInfo.xml` + cover thumbnail for each new archive (from the `info.json` that `--write-info-json` writes,
   added automatically for `--cbz`/`--zip` tasks), "move when finished", Kavita rescan, auto-retry scheduling,
   messages and notifications.
4. Background jobs (APScheduler): low-disk guard (60 s), stuck-task guard (60 s, log age), keep-awake (30 s,
   `SetThreadExecutionState`), recycle-bin / thumbnail clean-up (6 h), cron schedules, one-off retry/restart/resume
   jobs. At start-up, tasks that still had a `lock` file are resumed (unless switched off).
5. `_parse_run()` turns the log + events into the per-gallery timeline used by the Details and Stats tabs.

## Settings files (config/)
`gallery-dl.conf`, `task_concurrent_max.txt`, `low_disk_gb.txt`, `notify.json`, `auto_retry.json`,
`watchdog.json` (stuck restart + resume), `library.json` (ComicInfo + Kavita), `password.txt` (password hash),
`messages.json` (bell), `site_kinds.json`, `oauth_cache/`, `extractors/` (custom site modules).

## HTTP endpoints (all local)
| Path | Purpose |
|---|---|
| `GET /tasks`, `POST /tasks` | page; create/edit a task |
| `POST /tasks/<slug>/action` | run, stop, pause, retry_failed, add_urls, duplicate, delete, clear_logs, delete_archive, delete_cookies |
| `POST /tasks/bulk` | run, stop, pause, unpause, archive, unarchive, delete for several tasks |
| `POST /api/tasks/<slug>/archive` | archive / unarchive one task (JSON) |
| `GET /api/messages`, `POST /api/messages/archive` | the bell |
| `GET /today`, `GET /thumbs/<name>` | Today page and its covers |
| `GET/POST /login`, `POST /logout` | only used when a password is set |
| `GET /api/kavita/status` | optional Kavita: installed, version, port, running, install progress |

## Optional Kavita
`kavita/` holds Kavita's unmodified Windows release (from `api.github.com/repos/Kareadita/Kavita/releases/latest`,
SHA-256 checked against the digest GitHub publishes) plus `version.txt`. Before the first start the installer
sets a free port and `127.0.0.1` in `kavita/Kavita/config/appsettings-init.json`, then uses Kavita's API to
register the admin account, create a Manga-type library on `library/`, and store the account's API key in
`config/library.json`. A comics folder outside `library/` is linked in with a directory junction (re-created at
start-up if the folder moved). Start/Stop only act on the process whose path is this folder's `Kavita.exe`.
| `GET /api/tasks`, `/api/queue`, `/api/disk` | status for polling |
| `GET /tasks/<slug>/run`, `/run/item/<i>`, `/runs`, `/runs/<id>` | run tracker + reports |
| `GET /tasks/<slug>/logs[?tail=N]`, `/logs/stream` (SSE), `/logs/download[?plain=1]` | logs |
| `GET /quick`, `POST /quick`, `/quick/log`, `/quick/stop` | Quick Download |
| `GET/POST /config`, `/api/tools/*`, `/api/config/*`, `/config/backup`, `/config/restore` | settings |
| `/api/oauth/*`, `/api/browser-cookies/scan`, `/api/browser-cookies/import` | logins |

All POSTs require the CSRF token (`<meta name="csrf-token">`, sent as `X-CSRFToken` for JSON calls).

## Building a release
```
python\python.exe tools\make-release.py --version 1.0.0 --forbid <words that must not appear>
```
Downloads + verifies the portable Python, installs `requirements.txt` without bytecode caches, removes
launcher .exe files (they embed the build path), writes `LICENSES/` + `THIRD-PARTY-NOTICES.txt`
(`tools/collect-licenses.py`), scans every file for forbidden words, and zips it.
