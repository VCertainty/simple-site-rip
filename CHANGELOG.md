# Changelog

## 1.7.0
- **Download progress for video tasks:** the log shows one `[progress] 42% …` line per whole percent (size and
  speed included), and the Details tab shows a *Downloading now* bar under the donut while a file downloads.
- **Copy the log:** a copy button next to *Pause refresh* on the Logs tab (also works over plain http).
- Fixed: yt-dlp's YouTube challenge solver (yt-dlp-ejs) is now updated together with yt-dlp, both at start-up
  and by *Update yt-dlp*. A newer yt-dlp rejects the older solver, so most YouTube formats went missing
  ("n challenge solving failed").
- Fixed: *Duplicate* lost a task's type and settings: a copied video task ran as a plain gallery-dl task
  ("Unsupported URL"), and reading direction and the "move to" folder were dropped.

## 1.6.0
- **Video & audio tasks.** A task now has a type: *Reading* (as before) or *Video & audio*, picked for you from
  the first link. Video tasks save from video sites through yt-dlp: single videos, **whole playlists** and
  channels, with a quality cap, a choice of video with sound, video only or audio only (MP3), four sound levels
  (Low, Medium, High, Lossless) and *English subtitles*. Each playlist gets its own folder and a `.m3u8` playlist file that VLC plays in order. Re-running a playlist task fetches only
  new videos, and one broken video no longer stops the rest. Videos streamed in pieces download 4 pieces at
  once. Quick Download handles video links too.
- Video & audio downloads have their own folder (Config > Video & audio, default `videos`), kept apart from
  reading downloads. The task list has *Reading* / *Video* filter chips.
- **Install video tools** (Config > Video & audio): one click downloads ffmpeg (HD video, MP3) and deno (needed by
  some sites) from their official GitHub releases into the program folder, checksum-checked. Still portable.
- **Right-click "Send to SSR"** for Chrome, Edge and Brave: a small extension in the new `browser-extension`
  folder sends a link, highlighted link text or the page to Quick Download (double-click *SSR - Add right-click to Edge/Chrome/Brave.bat* to install).
- **More video options:** sponsor segments marked as chapters (nothing cut), cover art, tags and chapters
  embedded, subtitle languages and automatic subtitles, skip Shorts / livestreams / short videos / older
  uploads, keep only the newest N, split an album into tracks by chapter, even out volume, and Jellyfin/Kodi
  `.nfo` files and posters (Config > Video & audio). Files start with the upload date.
- **Series tools for reading tasks:** reading direction and preferred translation groups per task; *Site moved?
  Replace domain* for every task at once; *Missing chapters* with *Fetch them*; the *Finished* alert names new
  chapters; scheduled runs skip series quiet for 6+ months (Config > Task Scheduler); optional series details
  from AniList (Config > Library).
- **At most 2 tasks per site at once** by default (Config > Task Scheduler, adjustable).
- **Logins in plain words:** an expired or soon-expiring login, a not-a-bot check or an unreachable site gets a
  clear message with what to do.
- Fixed: a series link that downloaded many chapters only renamed and moved its first chapter.
- New dependencies: `yt-dlp-ejs` and `curl_cffi` (yt-dlp's recommended companions), and `mutagen` (cover art in audio files).

## 1.5.1
- **Easier schedules.** *Recurring* now has a Time box (24-hour, 15:00 to start with), M T W T F S S day boxes
  and Daily / Weekly / Monthly (Monthly = the first ticked weekday of each month). *Custom* still takes a cron
  schedule, and a task with a schedule the boxes can't show opens in Custom.
- **Fix: weekday numbers in a cron schedule ran a day late.** `0 3 * * 0` (Sunday in cron) ran on Mondays.
  Schedules are now passed to the scheduler with day names, and the "next run" shown matches when it really runs.
- **Common options cut to 5, always shown:** .cbz, newest 25, oldest 25, .zip, and a 6 MB/s speed limit. The
  other options are under an *Advanced options* switch.
- **Fix: "Only the newest posts / chapters" downloaded every chapter of a series.** It only limited posts.
  *Newest 25* now takes the 25 newest chapters (or posts), and the new *Oldest 25* takes the first 25 chapters,
  for trying a new series.
- **New tasks remember what they downloaded** (`--download-archive archive.sqlite` is in the starting command).
- The *gallery-dl options* tick boxes are hidden unless you turn them on in Config > Task Scheduler.
- **Quick Download** now keeps a download archive, and saves the pages of a series chapter into one folder per
  series as `Series Chapter 1 Page 1.jpg`, so every chapter sorts in order in the same folder.

## 1.5.0
- **Chapter files are named after their series.** Manga chapters used to come out as `c001.cbz`, `c002.cbz`
  with nothing saying which series they belong to. They're now `Series Name c001.cbz`. The series name comes
  from the site, so it's right even when one task downloads several series. Single galleries keep their name.
  Turn it off in Config > Reading library.
- **Fix: "When finished, move to" mixed up series.** It moved every chapter into the top of the folder, so
  chapters of different series landed side by side, and a second series' `c001.cbz` was refused as "already
  there". Chapters now keep their `<site>/<series>/` folders. Single galleries still go to the top folder.
- `ComicInfo.xml` for a chapter now includes its series and chapter number, so comic readers such as Kavita
  group and order chapters correctly.

## 1.4.3
- No changes to how the app works. This release is about the code, for anyone who wants to read, change or
  copy it:
  - The code is split from one large `app/app.py` into the `app/ssr/` folder, one file per area (task engine,
    web pages, reading library, Kavita, and so on). Every function has a short description.
  - Automatic tests in the source code on GitHub (`tests/`, run with `python -m pytest`).
  - A much fuller developer guide (`docs/HOW-IT-WORKS.md`): a map of the code, a glossary, recipes for common
    changes and notes for running it on Linux or macOS.
- Upgrading by copying files: replace the **whole** `app` folder (it now has an `ssr` folder inside), not just
  `app.py`.

## 1.4.2
- Config > **About** is now its own tab: version, credits and licences, with buttons to read this app's licence,
  the original project's licence and the third-party notices in the browser.
- Credit and MIT licence notice for the original project Simple Site Rip is based on (README, `LICENSES`,
  `THIRD-PARTY-NOTICES.txt`).

## 1.4.1
- **Fix:** Organise & tag no longer touches files whose source link is on a site that isn't in `organise_sources`
  (for example chapters of a series in their own folders). Before, the weekly full check could move them into
  artist folders.
- Age rating: add `"organise_age_rating": {"<site>": "X18+"}` to `config/library.json` and Organise & tag writes
  `<AgeRating>` into `ComicInfo.xml` for that site's files, including ones tagged before. Kavita uses it for its
  age-rating filters and per-user age limits.

## 1.4.0
- Reading library: **Organise & tag** (Config > Library). Looks up each gallery on its source site (details only,
  nothing is downloaded again), writes the full tags, characters, parody, group and artist into its `ComicInfo.xml`,
  and moves each file into a folder named after its artist.
- Runs by itself: new files in the comics folder every 10 minutes and a full check every Sunday at 4 am, plus an
  **Organise & tag now** button with live progress. Files already tagged are skipped; galleries a site no longer has
  are retried after 30 days. Kavita rescans after each run that changed something.
- Files without a source link in their `ComicInfo.xml` can be matched by the ID at the start of their name: add
  `"organise_sources": {"<site>": "https://<site address>/{id}/"}` to `config/library.json`, where `<site>` is the
  prefix of the page names inside the file.

## 1.3.0
- Config > UI: personal font, text size, colours (text, headings, accent, links, buttons, tooltips, backgrounds), corners and a background picture, with live preview.
- Config > UI: installed font + weight for titles, tabs & buttons, tooltips and body text; ALL-CAPS for titles, tabs and buttons.
- Config > UI: hex codes for every colour; page and panel pictures with Fill / Fit / Stretch / Tile / Centre and darken.

## 1.2.0
- Reading library: `ComicInfo.xml` added to each new .cbz/.zip; Kavita rescan after runs; backfill for existing files.
- One-click **Install Kavita** (optional, downloaded from Kavita's official release): account, library and rescans
  set up automatically; Start/Stop/Update/Remove; starts with Simple Site Rip.
- Phone: bottom tab bar; task list and task as separate screens; swipe to run/stop or archive; pull to refresh.
- Links sent from the bookmarklet / Share Sheet can be added to a chosen task.
- Today page shows covers of galleries saved today.

## 1.1.0
- Archive tasks: a box icon on each task hides it from All and the status views (and skips its schedule);
  a new **Archived** view lists them. Bulk Archive / Unarchive in Select mode.
- Message bell with unread count and a warning bar for problems that need attention.
- Auto-retry failed URLs after a wait (Config > Task Scheduler), and the PC is kept awake while downloading.
- Sort the task list; "Add URLs to this task"; warning when URLs are already in another task.
- Deleted tasks go to a recycle bin for 30 days (Config > Backup & Restore > Recently deleted).
- Home-screen app icon and full-screen mode on phones.
- Stuck tasks restart automatically; interrupted tasks resume after a restart; optional start with Windows.
- Per-task "When finished, move to" folder.
- Optional password (Config > Security).
- Today page: everything downloaded today across all tasks.
- "Send to Simple Site Rip" bookmarklet and iPhone Shortcut instructions (Quick Download).

## 1.0.0
First public release.

- Tasks with schedules, per-task download folder, split big URL lists, bulk actions.
- Run tracker with per-gallery results, progress donut, Retry failed, safe Stop, run reports.
- Troubleshooting bundle (secrets removed), DEBUG log per run.
- Browser-cookie import and OAuth sign-in; ntfy / Discord notifications; low-disk stop.
- Drafts kept between pages, Reset on every form, hover tips with examples, dark/light theme.
- Portable Windows build: one folder, runs from USB, works offline.
