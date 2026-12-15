# Features - full guide

Hover over (or press and hold, on a phone) any button or field in the app to see what it does, with an example.
The **? Tips** switch in the top bar turns those tips on and off.

## Tasks page

### The task list (left)
- **+ New** - create a task. **☑ Select** - tick several tasks and **Run / Stop / Pause / Unpause / Archive /
  Unarchive / Delete** them together.
- **Sort** the list by name, last run, most URLs or most failed links.
- **Filter** box and **status chips** (Running, Idle, Paused, Error, Archived) narrow the list. Your choice is remembered.
- **Archive** a task with the box icon on the far right of its row: it disappears from **All** and the status
  chips, the header shows how many are archived, and its schedule no longer runs. Find it again under
  **Archived** and click the icon once more to bring it back. Nothing is deleted. Select mode can archive or
  unarchive several tasks at once.
- Each task shows its status dot, number of URLs, next scheduled run and - while running - progress like `148/294`.
- **Task queue** shows how many tasks run at once out of the allowed maximum; extra tasks wait their turn.
- **Downloads disk** shows free space on the downloads drive.

### Creating / editing a task
| Field | What it does | Example |
|---|---|---|
| Task name | Name in the list | `Siterip XYZ Example` |
| Type | **Reading** (comics, manga, galleries, pictures) or **Video & audio** (video sites). Picked for you from the first link | |
| Video options | Video & audio tasks only: quality cap (best, or up to 2160p-480p), *Save* (video with sound / video only / audio only MP3), *Sound* (Low / Medium / High / Lossless: MP3 at 128 / 192 / 320 kbps, or with video the site's sound up to about 64 / 160 kbps / its best (AAC, so it stays MP4); Lossless keeps the site's own audio unconverted), *Whole playlist*, *Mark sponsors as chapters*, subtitles (languages, automatic ones), for audio *Split into tracks by chapter* and *Even out volume*; *Playlist & channel options*: skip Shorts / livestreams, skip shorter than N minutes, only uploaded from a date, keep only the newest N | Up to 1080p, video with sound, Medium |
| Series options | Reading tasks only: *Reading direction* (written into each chapter for Kavita) and *Preferred groups* (on sites where several translation groups post the same chapter, only theirs are downloaded) | Right to left, `Group A` |
| URLs | One link per line, as many as you like (or upload a .txt, up to 10 MB) | `https://example.com/gallery/12345` |
| Download folder | Where this task saves; empty = the default folder: `downloads` for reading, `videos` for video & audio | `E:/Downloads/Art` |
| When finished, move to | After each run, galleries finished in that run (the `.cbz`/`.zip` or the folder) move here. Chapters of a series keep their `<site>/<series>/` folders; single galleries go into the top folder | `E:/Comics` |
| Split into tasks | Shares a big list over N tasks that run side by side (new tasks only) | `8` |
| Schedule | *Run once / on demand* or *Recurring*: a 24-hour time, day boxes (M T W T F S S) and Daily / Weekly / Monthly. Monthly runs on the first ticked weekday of each month. *Custom* takes a cron schedule | `15:00`, tick S, Monthly = the first Sunday of each month at 3 pm |
| Cookies | A `cookies.txt` for sites that need you logged in | |
| OAuth site | For sites that use OAuth sign-in (see Config → OAuth) | `DeviantArt` |
| gallery-dl options | Tick boxes that add options to the command. Hidden unless turned on in Config → Task Scheduler | |
| Command | The exact gallery-dl command the task runs (editable) | `gallery-dl --download-archive archive.sqlite --cbz --input-file urls.txt` |
| Common options | 5 ready-made options, always shown: .cbz, newest 25, oldest 25, .zip, 6 MB/s limit. 11 more under *Advanced options*. *Recommended* ones suit the sites in your URLs, *Not useful here* ones don't | |

- **Newest / oldest 25:** gallery-dl lists a series' chapters oldest first. *Oldest 25* takes chapters 1-25
  in that order (`--chapter-range 1-25 -o chapter-reverse=false`); *Newest 25* turns the list round first (`-o chapter-reverse=true`).
  On profiles and feeds, which list newest first, *Newest 25* takes the 25 newest posts (`--post-range 1-25`).
- New tasks start with `--download-archive archive.sqlite`, so later runs skip what was already downloaded.
- **Video & audio tasks** save MP4 files (with or without sound) or MP3 files into `<download folder>/<task name>/`.
  A playlist or channel link downloads every video into its own subfolder with a `.m3u8` playlist file (VLC
  plays it in order); run it again later to fetch only new ones. A broken video is
  skipped rather than stopping the list. The task list's *Reading* / *Video* chips show one kind at a time.
- **Site moved?** The box under the disk meter replaces a site's old domain with its new one in every task.
  It checks first that gallery-dl knows the new domain (tick *change anyway* to skip that). When a run fails
  because a site can't be reached, the error says so and points here.
- **Missing chapters** (task Details, reading tasks): gaps in a series' chapter numbers, with *Fetch them* to
  download just those again. Some sites skip numbers on purpose, so it's a hint.
- **New-chapter alerts:** the *Finished* notification names the new chapters per series.
- **Duplicate check:** when you save a task, you're told if any of its URLs are already in another task.
- **Drafts:** anything you type, tick or attach (even a URL file) is kept when you visit another page and come back.
- **Reset** puts the whole form back to a clean slate.

### Task tabs
- **Details** - the run tracker: a headline (e.g. *All 294 downloads finished*), one line per link with ✓ / ✕ /
  spinner, *Saved 33 pages in 42s*, and **Details** for the file names, packed `.cbz`, skips, rate-limit waits,
  errors and times. The **donut** shows Completed / In progress / Broken / Not started. While a video task
  downloads a file, a **Downloading now** bar under the donut shows its percentage, size and speed.
  **+ Add URLs to this task** adds links without editing the whole list (ones already there are skipped).
  Buttons: **Run**, **Stop**, **Pause** (blocks runs until unpaused), **Retry failed (N)**,
  **Download Logs** (troubleshooting .zip), **Duplicate** (a copy with the same links and settings, including
  its type and video options), **Clear Logs**, and the danger zone
  (**Delete Archive**, **Delete Cookies**, **Delete Task** - downloaded files are always kept, and a deleted task
  stays in the recycle bin for 30 days: Config → Backup & Restore → *Recently deleted*).
- **Logs** - the live output of the current run (last 500 lines). *Pause refresh* freezes it for reading;
  the **📋** button next to it copies the log text. Video tasks log one `[progress] 42% …` line per whole percent.
- **Recent** - thumbnails of the latest files (switch on to show).
- **Stats** - a report per run: started, finished, duration, URLs processed, galleries downloaded / already had /
  failed, images, total size, speed, rate-limit waits, errors, URL list name, mode, folder, command, and a
  table of every gallery. The last 20 runs are kept.
- **Edit** - change everything about the task.

### How Stop and Retry stay safe
- With *Remember what was downloaded* (the download archive), a gallery is only recorded once it finished
  **without errors** (`"archive-mode": "memory"`).
- **Stop** removes the gallery that was half-downloaded in ZIP/CBZ mode, so the next run downloads it fresh.
- **Retry failed** runs the same command with only the links that had errors in the last run.

### Long runs without babysitting (Config → Task Scheduler)
- **Of those, from the same site** - how many tasks for one site may run at once (default 2), so a site
  doesn't slow you down or block you. Raise it if you like.
- **Skip quiet series after (months)** - scheduled runs skip series with no new chapter for that long
  (default 6, 0 = never). Running a task by hand still checks every series.
- **Auto-retry failed links** - after a run with errors, only the failed links run again after a wait
  (default: 2 times, 10 minutes apart). 0 turns it off.
- **Restart stuck tasks** - a running task that writes nothing to its log for N minutes (default 15) is stopped
  and started again (finished galleries are skipped), up to N times (default 2); after that it is stopped.
- **Resume interrupted tasks** - tasks that were running when the program closed or the PC restarted start again
  automatically on the next start.
- **Keep the PC awake** while any task downloads; it can sleep normally when nothing runs.
- **Start with Windows** (optional) - starts minimised when you sign in.

## Quick Download
Download a single link right now with the global settings, no task needed. Shows a live log and recent files.
- It keeps its own download archive (`config/quick/archive.sqlite`), so a link already downloaded is skipped.
- A video link goes to the video folder (`videos/Quick downloads/`) with the default video options.
- Chapters of a series are saved as loose pages in one folder per series, named
  `Series Chapter 1 Page 1.jpg`, so every chapter sorts in order in the same folder. Other links keep
  gallery-dl's usual names.

**Send pages here in one tap** (bottom of the page):
- **Computer:** drag the *Send to Simple Site Rip* button to the bookmarks bar; click it on any gallery page.
- **Right-click (Chrome, Edge, Brave):** the extension in `browser-extension/` adds *Send link / highlighted link /
  this page to SSR Quick Download* to the right-click menu. Highlighted text without `https://` gets it added.
  Install: double-click *SSR - Add right-click to Edge / Chrome / Brave.bat* in that folder; it opens the
  Extensions page, copies the folder path and shows the 3 clicks left (Developer mode, Load unpacked, paste).
- **iPhone / iPad:** a two-step Shortcut (shown on the page) adds *Simple Site Rip* to the Share Sheet.
- A link arriving this way can be downloaded now **or added to a task** you pick from a list.

## Today
Everything that ran today across all tasks: runs, galleries saved, failed links, files and size, a cover for
each gallery saved today (packed `.cbz`/`.zip`), and a table of every run with links to its task.

## Messages (the bell)
- The bell in the top bar counts new messages: tasks finished or failed, everything done, low-disk stops,
  skipped schedules, auto-retries, stuck-task restarts, moved downloads, resumed tasks, and logins that have
  expired or expire soon (in plain words, with what to do) or a site that can't be reached.
- **Archive** one message or **Archive all**; the *Archived* tab keeps them for 30 days. The list is shared by all
  your devices.
- Warnings and errors also show in a **bar under the top bar** until you archive them (**✕**) or open them (**View**).

## Config page
- **Config** - edit gallery-dl's settings (JSON) with syntax checking; **Load default config from GitHub**
  (backs up your file first); **Tool versions** (update gallery-dl / yt-dlp; yt-dlp's YouTube challenge solver
  is updated with it); **Config updates** (adds new
  options from gallery-dl's example config for sites you use).
- **OAuth** - sign in to sites that use OAuth; **Import cookies from your browser** (Opera, Opera GX, Chrome,
  Edge, Brave, Firefox - shows which are ready, open/locked, or use encryption only the browser can read).
- **Task Scheduler** - how many tasks run at once; the low-disk stop limit; auto-retry; stuck-task restart;
  resume interrupted tasks; start with Windows; show the *gallery-dl options* tick boxes on the task forms.
- **Notifications** - ntfy and/or Discord messages when a task finishes, fails, the disk is nearly full,
  or everything is done. *Save & send test* checks it.
- **Backup & Restore** - *Recently deleted* (restore a deleted task within 30 days), a .zip of chosen tasks
  (and settings), and restoring one.
- **Library** - add `ComicInfo.xml` to each new `.cbz`/`.zip` (on by default; chapters also get their series and
  chapter number); name chapter files after their series, `Series Name c001.cbz` instead of `c001.cbz` (on by
  default, manga sites only); Kavita address + API key so Kavita
  rescans after each run; *Look up series details* (summary, genres, status from AniList; only the series name is
  sent); *Add ComicInfo.xml to existing files* in a folder (details from the file names).
- **Organise & tag** - full tags, characters, parody, group and artist from the source site into each file's
  `ComicInfo.xml`, and artist sub-folders; automatic (every 10 min for new files, weekly full check) or *Organise & tag now*.
  Files from other sites (e.g. series chapters) are left where they are. Optional age rating per source
  (`"organise_age_rating"` in `config/library.json`) is written into `ComicInfo.xml` for Kavita.
- **UI** - your own look: font, text size, corners, and colours for text, secondary text, headings, accent, links,
  button text, tooltip text and background, page and panel background - pick a colour or type its hex code (e.g.
  `#1E3A8A`); pictures for the page and for the panels, each positioned Fill, Fit, Stretch, Tile or Centre with a
  darken slider (the page picture also has see-through panels and blur). A live preview shows changes before you **Save look**; **Reset to standard** undoes
  everything. Saved for all your devices.
  *Fonts for parts of the page*: an installed font and weight for titles, tabs & buttons, tooltips and body text,
  and **ALL-CAPS** for titles, tabs and buttons (tooltips keep normal text). Fonts are used by name only - nothing is
  uploaded - so they show on devices that have them installed.
- **About** - version, credits (including the original project this app is based on) and every licence,
  viewable in the browser.
- **Security** - an optional password. Each browser/device signs in once (remembered for 30 days).

## Reading on your phone (Kavita)
[Kavita](https://www.kavitareader.com/) is a free, open-source comic reader (a separate program by the Kavita team,
GPL-3.0). Simple Site Rip can install and set it up for you:

1. Config → **Library** → *Kavita reader*: choose a Kavita **username** and **password**, keep or change the
   **comics folder** (default `%APPDIR%/library/Comics`, inside the program folder), press **Install Kavita**.
2. It downloads Kavita's official release (about 120 MB, about 265 MB once unpacked, checksum-checked), unpacks it into the `kavita` folder,
   picks a free port, creates your account and a *Comics* library, and switches on `ComicInfo.xml` + rescans.
   Nothing is installed on Windows; the folder stays portable.
3. **Open Kavita** and sign in. New tasks move finished downloads to the comics folder, and Kavita shows them
   with title, artist, tags and language.

Afterwards the card has **Open / Start / Stop / Update / Remove** and *Start Kavita together with Simple Site Rip*.
Remove keeps your comics. A comics folder outside the program folder (e.g. `E:/Comics`) is linked into Kavita's
library folder automatically, because Kavita needs each library to contain sub-folders.
Kavita only listens on this PC (`127.0.0.1`); to read on your phone, open it the same way you open Simple Site Rip
from other devices (e.g. Tailscale).

Already have Kavita? Skip the install and enter its address and API key (Kavita: *Settings → Account*) under
*Reading library* instead.

## On a phone
- **Add to Home Screen** (Safari: Share → Add to Home Screen) for an app icon and full-screen view.
- A **tab bar** at the bottom: Tasks, Quick, Today, Config. The bell stays at the top.
- The task list and a task open as **separate screens**; *‹ Tasks* (or the phone's Back) returns to the list.
- **Swipe** a task right to **Run** (or **Stop** while running), left to **Archive** / **Unarchive**.
- **Pull down** on the task list to refresh.

## Portable
- All paths inside the folder are stored as `%APPDIR%`, so the folder can move between drives and PCs.
- `config\port.txt` changes the port (default 8088).
- gallery-dl and yt-dlp update themselves at start when online; offline, the installed versions are used.

## Files and folders
```
SimpleSiteRip/
  Start Simple Site Rip.bat   start here
  start.py                    the launcher
  app/                        the web interface (the code is in app/ssr/, see docs/HOW-IT-WORKS.md)
  python/                     portable Python + gallery-dl, yt-dlp (created by setup in source checkouts)
  config/                     gallery-dl.conf, settings, custom site modules (config/extractors)
  tasks/<task>/               urls.txt, command.txt, cron.txt, logs, archive.sqlite, run reports
  trash/                      deleted tasks (kept 30 days)
  downloads/                  default download folder
  cache/                      gallery-dl caches, cover thumbnails for Today (kept 7 days)
  LICENSES/, THIRD-PARTY-NOTICES.txt, LICENSE
```
