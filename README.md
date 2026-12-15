<p align="center"><img src="app/static/logo.svg" width="96" alt="Simple Site Rip logo"></p>

<h1 align="center">Simple Site Rip</h1>

<p align="center"><b>A simple, friendly Windows app for saving image galleries from websites.</b><br>
Paste links, press Run, watch it work. Powered by <a href="https://github.com/mikf/gallery-dl">gallery-dl</a> (300+ supported sites).</p>

<p align="center">
  <a href="../../releases/latest"><b>⬇ Download the latest version</b></a> ·
  <a href="docs/SETUP-GUIDE.md">Step-by-step setup guide</a> ·
  <a href="docs/FEATURES.md">All features</a> ·
  <a href="docs/TROUBLESHOOTING.md">Help &amp; troubleshooting</a>
</p>

---

## What is it?

Simple Site Rip is a small program you run on your own PC. It opens in your web browser and lets you
save the images from galleries, artist pages, image boards and manga/comic sites - and videos and music from
video sites - using the free, open-source downloaders **gallery-dl** and **yt-dlp** under the hood, without ever
typing a command.

- **Portable** - one folder. Run it from anywhere, even a USB stick. Nothing is installed on Windows.
- **One click to start** - double-click `Start Simple Site Rip.bat` and your browser opens.
- **Works offline** - the interface needs no internet (only downloading does).
- **Private** - it only listens on your own PC (`127.0.0.1`). No accounts, no telemetry, no ads.

## Quick start (3 steps)

1. **Download** `SimpleSiteRip-…-windows-x64.zip` from the [latest release](../../releases/latest).
2. **Unzip** it anywhere you like (for example `C:\SimpleSiteRip` or a USB stick).
3. **Double-click** `Start Simple Site Rip.bat`. Your browser opens at <http://127.0.0.1:8088>.

New to this? The **[step-by-step setup guide](docs/SETUP-GUIDE.md)** walks through every click, with pictures.

> **Only download Simple Site Rip from `github.com/VCertainty/simple-site-rip`.** Copies on other websites may
> contain malware.

## Videos and music (optional)

Simple Site Rip can also save videos and audio from video sites: one video, a whole playlist or a channel.

1. Open **Config > Video & audio** and press **Install video tools** (one time: about 135 MB to download, 305 MB on disk).
2. Make a **New** task, paste the links and choose **Type: Video & audio**. It's chosen for you when the first
   link is a video. Pick the quality, what to save (video with sound,
   video only, or audio only as MP3), the sound level (Low, Medium, High or Lossless), *Whole playlist* or
   *English subtitles*.
3. Press **Run**. Videos go into the `videos` folder, one folder per task (you can change it on the same Config tab).
   Each playlist gets its own folder inside, with a playlist file (`.m3u8`) that VLC opens to play it in order.
   Run a playlist task again later and it only fetches the new videos.
   Under *Playlist & channel options* you can skip Shorts and livestreams, short videos or older uploads, and
   keep only the newest N. Sponsor segments become chapters you can skip (nothing is cut).

**Where the video tools come from.** Simple Site Rip downloads these two free programs for you, only from their
official pages, and checks every file's checksum. You never need to look for them yourself.

| Program | What it does | Official page |
|---|---|---|
| **ffmpeg** | joins picture and sound for HD video, makes MP3s | `github.com/yt-dlp/FFmpeg-Builds` (builds of `ffmpeg.org`) |
| **deno** | lets some sites (such as YouTube) list their videos | `github.com/denoland/deno` (the `deno.com` project) |

> ⚠️ **Watch out for fake download sites.** If you ever download any of these programs by hand, check that the
> address bar shows exactly one of the addresses above: `github.com/...`, `ffmpeg.org` or `deno.com`. Search
> results and ads often lead to look-alike sites with names such as "ffmpeg-free-download" or "deno-installer" on
> other domains. Those can bundle malware.

Video sites change often, so a site may sometimes stop working until yt-dlp is updated. Simple Site Rip updates it
by itself at start; you can also update it under **Config > Tool versions**. Some sites only show a video when
you're logged in. Add a `cookies.txt` to the task for those.

## Right-click "Send to SSR" (Chrome, Edge, Brave)

A small extension in the `browser-extension` folder adds **Send link to SSR Quick Download** to the right-click
menu, for links, highlighted link text and the page itself. It opens the Quick Download page with the link filled
in; nothing downloads until you press Download. It's part of Simple Site Rip, not from any extension store.

1. In the `browser-extension` folder, double-click **SSR - Add right-click to Edge.bat** (or the Chrome or Brave
   one). It opens the browser's Extensions page and copies the folder's path for you.
2. Follow the 3 steps it shows: turn on **Developer mode**, press **Load unpacked**, then paste the path
   (Ctrl+V) into the folder window's address bar and press **Select Folder**.
3. Leave the folder where it is: the browser loads the extension from it.

Browsers don't let any program add an extension by itself (a rule against malware), which is why these few
clicks are needed once. Developer mode only lets you load extensions you pick yourself.
Only if Simple Site Rip runs on another computer: open the extension's **Details > Extension options** and enter
the address you open it with.

## Screenshots

| Task details: live progress and results | A new task with suggested options |
|---|---|
| ![Task details](docs/images/task-details.png) | ![New task](docs/images/new-task.png) |
| **Scheduling: time, days, daily / weekly / monthly** | **Run report (Stats)** |
| ![Scheduling](docs/images/schedule.png) | ![Stats](docs/images/stats.png) |
| **Settings (Task Scheduler)** | **Today: everything downloaded today** |
| ![Settings](docs/images/config.png) | ![Today](docs/images/today.png) |
| **On a phone** | |
| <img src="docs/images/phone.png" width="300" alt="Phone view"> | |

## Features at a glance

- **Tasks** - save a list of links plus options once, then run it any time with one click.
- **Scheduling** - let a task run by itself: pick a time (24-hour), tick the days (M T W T F S S) and choose
  daily, weekly or monthly, e.g. new chapters every Saturday at 15:00, or the first Sunday of each month.
  Anything else (every 30 minutes, every 6 hours) can be typed as a cron schedule.
- **Quick options** - the 5 options most people need (comic file, newest or oldest 25 chapters, zip, speed
  limit) are one click away under the command; more are under *Advanced options*.
- **Live progress** - one line per link: what was saved, skipped or failed, with times, sizes and a progress donut.
  Video downloads also show their percentage, both in the log and as a bar under the donut.
- **Retry failed** - re-run only the links that had errors. **Stop** cleans up half-finished galleries.
- **Run reports** - when each run started and finished, how many images, total size, speed, and every gallery.
- **Videos and music** - single videos, whole playlists or channels from video sites, up to the quality you
  choose, as MP4 (with or without sound) or MP3, into their own folder, with a VLC playlist file per playlist. See [Videos and music](#videos-and-music-optional).
- **Comic files** - pack each gallery into one `.cbz` (comic reader) or `.zip` file. Chapters are named after
  their series (`Series Name c001.cbz`), even when one task downloads several series.
- **Split big lists** - share thousands of links over several tasks that download side by side.
- **Hands-off long runs** - stuck tasks restart by themselves, failed links are retried after a wait,
  interrupted tasks resume after a restart, and the PC is kept awake while downloading.
- **Finished downloads move themselves** to a folder you choose (e.g. your comics library), keeping each
  series in its own folder.
- **Reading library** - one click installs the free [Kavita](https://www.kavitareader.com/) comic reader into the
  program folder and sets it up (account, library, rescans). Each `.cbz` gets a `ComicInfo.xml` (title, series and
  chapter number, artist, tags, language, pages, source), so new galleries appear in Kavita - also on your phone - by themselves.
- **Organise** - archive, sort and filter tasks; deleted tasks go to a recycle bin for 30 days.
- **Messages** - a bell with everything that happened, and a warning bar when something needs attention.
- **Today page** - what was downloaded today, with covers.
- **Phone friendly** - add it to your home screen, bottom tab bar, swipe a task to run or archive it,
  pull to refresh, and send links from any browser or the iPhone share sheet.
- **Per-task download folder**, **low-disk stop**, **phone notifications** (ntfy / Discord),
  **optional password**, **start with Windows**.
- **Logins** - import cookies straight from your browser, or sign in with OAuth (DeviantArt, Reddit, Pixiv…).
- **Helpful everywhere** - hover tips with examples on every button, drafts kept when you change pages,
  a Reset button on every form, dark/light theme.
- **Troubleshooting bundle** - one click downloads a .zip with everything needed to fix a problem
  (passwords and cookies removed).

See **[docs/FEATURES.md](docs/FEATURES.md)** for the full guide.

## Requirements

- Windows 10 (version 1803 or newer) or Windows 11, 64-bit.
- Disk space, plus room for your downloads. The zip has everything needed to start; the other two are optional
  one-click installs:

  | Part | Needed? | Download | On disk |
  |---|---|---|---|
  | Simple Site Rip (the zip) | Yes | 30 MB | about 115 MB |
  | Video tools (ffmpeg + deno) | Only for HD video and MP3 audio | about 135 MB | about 305 MB |
  | Kavita (comic reader) | Only to read on your phone | about 120 MB | about 265 MB, plus its library data |

  Everything together: about 285 MB to download and 0.7 GB on disk.
- Internet for downloading (and once for the first-start setup if you use the source code instead of the release).

## Is it safe? What does it change on my PC?

- It runs only inside its own folder. It does not install services or change the registry. It only adds a
  Startup entry if you tick *Start with Windows*, and only keeps the PC awake while downloads are running.
- It listens only on `127.0.0.1` (this PC). Other devices can't reach it unless you change that yourself.
- To remove it: close its black window and delete the folder. That's all.
- Windows may show a "Windows protected your PC" message the first time because the file is new to it -
  see the [setup guide](docs/SETUP-GUIDE.md#windows-protected-your-pc).

## Use it responsibly

Simple Site Rip is a tool. **You are responsible for what you download**: respect copyright, each website's
terms of service and the laws where you live. Only download content you have the right to save.
The authors provide the software "as is" with no warranty (see [LICENSE](LICENSE)).

## Credits and licences

Simple Site Rip is based on **[Artillery](https://github.com/ObviousViking/Artillery)** by ObviousViking,
used under the MIT licence ([LICENSES/Artillery.LICENSE.txt](LICENSES/Artillery.LICENSE.txt)). Thank you!

### Free for anyone, no permission needed

Simple Site Rip is **open source and free**. Its own code is released into the **public domain** under
[The Unlicense](LICENSE): use it, copy it, change it, share it, sell it or build on it, for any purpose, with
no need to ask or contact anyone. The parts based on the original project above stay under its MIT licence,
which only asks that its copyright notice and licence text are kept with copies.

The other licences to think about are those of the **third-party programs bundled with it**, listed
below. They are all free, open-source licences too. In practice: if you pass the program on, keep the
`LICENSES` folder and `THIRD-PARTY-NOTICES.txt` with it, and you're covered.

### Third-party parts (each keeps its own licence)

- **[gallery-dl](https://github.com/mikf/gallery-dl)** by Mike Fährmann - GPL-2.0 - does all the downloading.
  It's included unmodified. If you share a changed version of gallery-dl itself, the GPL asks you to share that source too.
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** - The Unlicense (public domain) - used by gallery-dl for some video sites.
- **[Kavita](https://github.com/Kareadita/Kavita)** by the Kavita team - GPL-3.0 - the optional comic reader. It is
  **not included** in the download: *Config → Library → Install Kavita* fetches the official release, unmodified,
  from Kavita's GitHub. Its source code is at that address.
- **Python** (python-build-standalone), **Flask**, **waitress**, **APScheduler**, **Bootstrap**, **CodeMirror** and others
  (permissive licences such as MIT, BSD, Apache-2.0 and the PSF licence) - every component, version and licence
  is listed in [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt), with the full texts in [LICENSES/](LICENSES).

Simple Site Rip comes with no warranty. You're responsible for how you use it, including respecting the
terms of the websites you download from.

## For developers

Want to read the code, change it or build your own version? Start with the
**[developer guide](docs/HOW-IT-WORKS.md)**. It has a map of the code, a glossary, step-by-step recipes for
common changes, and notes on the Windows-only parts if you want to run it on Linux or macOS.

- **Layout:** `start.py` starts the server. `app/app.py` is the short entry point, and the code is in
  `app/ssr/`, one module per area (task engine, web pages, reading library and so on). The pages are in
  `app/templates/` and the browser code is in `app/static/`. Every function has a docstring.
- **Run from source:** clone the repository and double-click `Start Simple Site Rip.bat`. The first start
  downloads a portable Python into `python\` (checksum-verified) and installs `requirements.txt`.
  Or, with your own Python 3.12+: `pip install -r requirements.txt`, then `python start.py`.
- **Tests:** `pip install -r requirements-dev.txt`, then `python -m pytest`. About 110 tests take a few
  seconds, need no internet and never touch your real tasks or settings.
- **Build the release zip:** `python\python.exe tools\make-release.py --version X.Y.Z`.
