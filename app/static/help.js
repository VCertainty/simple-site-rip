/* Simple Site Rip help tooltips.
 * Every button and field gets a hover tooltip (tap-and-hold on phones) that says
 * what it does and shows an example of what to put in it.
 * Entries are matched by CSS selector, optionally narrowed by the button's text.
 * Runs again whenever the page adds new elements, so JS-built buttons are covered.
 * Turn tips off/on with the "?" switch in the navbar (remembered per browser).
 */
(function () {
  'use strict';
  var KEY = 'ssr-help-tips';

  // [selector, text filter or null, what it does, example or null]
  var H = [
    // ── Navbar ────────────────────────────────────────────────────────────
    ['.navbar-brand', null, 'Go to Tasks (the start page).', null],
    ['a.nav-link', 'Tasks', 'Saved download jobs: a list of URLs plus gallery-dl options you can run again or on a schedule.', null],
    ['a.nav-link', 'Quick Download', 'Download a single URL right now without creating a task.', null],
    ['a.nav-link', 'Config', 'Global gallery-dl settings, tool updates, task limit and backups.', null],
    ['.theme-toggle-wrapper', null, 'Switch between dark and light theme. Remembered in this browser.', null],
    ['#helpToggleWrap', null, 'Turn these help tips on or off. Remembered in this browser.', null],
    ['.navbar-toggler', null, 'Show or hide the menu (small screens).', null],

    // ── Tasks: sidebar ───────────────────────────────────────────────────
    ['#btnSelect', null, 'Select mode: tick several tasks, then Run / Stop / Pause / Unpause / Delete them together. Press Done to leave.', 'tick 3 tasks → Run'],
    ['#bulkAll', null, 'Tick every task currently shown (respects the search and status filter).', null],
    ['#bulkNone', null, 'Untick all tasks.', null],
    ['#fBulk button[value="run"]', null, 'Start every ticked task. Paused tasks are skipped; extra tasks wait in the queue.', null],
    ['#fBulk button[value="stop"]', null, 'Stop every ticked task (queued ones are taken out of the queue). Half-downloaded ZIP/CBZ galleries are cleaned up.', null],
    ['#fBulk button[value="pause"]', null, 'Pause every ticked task so it cannot run until unpaused.', null],
    ['#fBulk button[value="unpause"]', null, 'Unpause every ticked task.', null],
    ['#fBulk button[value="archive"]', null, 'Archive every ticked task: hidden from All and the other views, and skipped by their schedules.', null],
    ['#fBulk button[value="unarchive"]', null, 'Bring every ticked task back from the archive.', null],
    ['#fBulk button[value="delete"]', null, 'Delete every ticked task that is not running (URL list, logs, archive). Downloaded files are kept.', null],
    ['#btnNew', null, 'Create a new download task.', 'a task called <code>Siterip XYZ Example</code> with a list of gallery URLs'],
    ['#taskSearch', null, 'Filter the task list by name as you type.', '<code>art</code> shows every task with "art" in its name'],
    ['#taskSearchClear', null, 'Clear the filter and show all tasks.', null],
    ['.t-filter-chip[data-filter="all"]', null, 'Show every task.', null],
    ['.t-filter-chip[data-filter="running"]', null, 'Show only tasks that are downloading right now.', null],
    ['.t-filter-chip[data-filter="idle"]', null, 'Show only tasks that are not running.', null],
    ['.t-filter-chip[data-filter="paused"]', null, 'Show only paused tasks (they will not run until unpaused).', null],
    ['.t-filter-chip[data-filter="error"]', null, 'Show only tasks whose last run ended with an error.', null],
    ['.t-filter-chip[data-filter="archived"]', null, 'Show only archived tasks. Archived tasks are hidden from All and the other views, and skip their schedule.', 'Unarchive one with its box icon to bring it back.'],
    ['.t-item', null, 'Open this task. Dot colour: green = running, grey = idle, orange = paused, red = last run failed.', null],
    ['#queueBox', null, 'How many tasks are running out of the maximum allowed at once (set in Config → Task Scheduler). Extra tasks wait in a queue.', '<code>16 / 16 running</code>'],
    ['#diskBox', null, 'Free space on the drive that holds the downloads folder.', null],

    // ── Tasks: new / edit form ───────────────────────────────────────────
    ['#cName, #eName', null, 'Name shown in the task list. Also used as the task\'s folder name under <code>tasks\\</code>.', '<code>Siterip XYZ Example</code>'],
    ['#cUrls, #eUrls', null, 'One URL per line, as many as you like (up to 10 MB). For a big list, uploading a .txt below works too. Galleries, artists, tags, searches and favourites all work.', '<code>https://example.com/gallery/12345</code><br><code>https://example.com/artist/some-artist</code>'],
    ['#cUrlsFile, #eUrlsFile', null, 'A .txt file with one URL per line, no size limit. On Edit it replaces the current list.', '<code>gallery-links.txt</code>'],
    ['#cDest, #eDest', null, 'Folder this task saves into. Leave empty for the default downloads folder. Changing it only affects future downloads.', '<code>E:/Downloads</code>'],
    ['#cSplit', null, 'Share the URL list out over this many tasks that download side by side (name-01, name-02 …). 1 = a single task.', '<code>8</code> with 4,000 URLs → 8 tasks of 500 URLs'],
    ['#bLoadUrls', null, 'Load the task\'s URL list into the box so you can edit it. Lists with thousands of lines can be slow.', null],
    ['#cModeManual, #eModeManual', null, 'The task only runs when you press Run.', null],
    ['#cModeCron, #eModeCron', null, 'The task runs by itself on a schedule: pick a time, the days and how often.', null],
    ['#cSchedTime, #eSchedTime', null, 'The time it runs, in 24-hour time by the clock on this PC.', '<code>15:00</code> = 3 pm · <code>03:30</code> = half past 3 at night'],
    ['.sched-days', null, 'Which days it runs. Weekly: every ticked day. Monthly: the first ticked weekday of each month. Not used for Daily.', null],
    ['.sched-freq', null, 'Daily, Weekly or Monthly. Custom lets you type a cron schedule for anything else, e.g. every 30 minutes.', null],
    ['#cSched, #eSched', null, 'Cron schedule: minute hour day-of-month month weekday.', '<code>0 3 * * *</code> = every night at 03:00<br><code>*/30 * * * *</code> = every 30 minutes<br><code>0 */6 * * *</code> = every 6 hours'],
    ['#fCreate input[name="cookies_file"], #eCookiesFile', null, 'A cookies.txt (Netscape format) exported from your browser while logged in. Needed for favourites, private content or Cloudflare-protected sites.', '<code>example.com_cookies.txt</code> from the "Get cookies.txt LOCALLY" extension'],
    ['#cOauthSite, #eOauthSite', null, 'Only for sites that log in through OAuth. Leave <b>None</b> for most sites.', '<code>DeviantArt</code>'],
    ['[data-flag="--write-metadata"]', null, 'Save a .json file next to every image with its title, tags, artist, etc.', '<code>001.jpg</code> + <code>001.jpg.json</code>'],
    ['[data-flag="--write-info-json"]', null, 'Save one info.json per gallery/profile with its details.', '<code>info.json</code>'],
    ['[data-flag="--write-tags"]', null, 'Save the tags of every image to a .txt file.', '<code>001.jpg.txt</code> → <code>full color, english</code>'],
    ['[data-flag="--mtime date"]', null, 'Set each file\'s modified date to the upload date on the site, so "sort by date" matches the site.', null],
    ['[data-flag="--zip"]', null, 'Pack each gallery into a .zip instead of a folder of images. For comic readers type <code>--cbz</code> in the Command box instead.', '<code>12345 Gallery Title.zip</code>'],
    ['[data-flag="--download-archive archive.sqlite"]', null, 'Remember every file downloaded, so later runs skip it even if you moved or deleted the file. Recommended.', null],
    ['[data-flag="--no-skip"]', null, 'Download files again even if they already exist. Normally leave this off.', null],
    ['[data-flag="-v"]', null, 'Verbose: very detailed log. Turn on when something isn\'t working.', null],
    ['[data-flag="--cookies cookies.txt"]', null, 'Use the cookies.txt uploaded for this task.', null],
    ['[data-flag="--cache-file gallery-dl-cache.sqlite3"]', null, 'Use the saved OAuth login for this task\'s site.', null],
    ['#cCmd, #eCmd', null, 'The exact gallery-dl command this task runs. The tick boxes edit it; you can also type extra options. <code>--config</code> and <code>--destination</code> are added automatically.', '<code>gallery-dl --input-file urls.txt --download-archive archive.sqlite --cbz</code>'],
    ['#fCreate button[type="submit"]', null, 'Save the new task. It will not start until you press Run (unless it has a schedule).', null],
    ['#fEdit button[type="submit"]', null, 'Save your changes to this task. A run in progress keeps its old settings until it ends.', null],

    // ── Tasks: detail panel ─────────────────────────────────────────────
    ['.t-tab[data-tab="details"]', null, 'Status, schedule and the Run / Stop / Pause buttons.', null],
    ['.t-tab[data-tab="logs"]', null, 'Live output of the current or last run.', null],
    ['.t-tab[data-tab="recent"]', null, 'Thumbnails of the latest downloaded files.', null],
    ['.t-tab[data-tab="stats"]', null, 'Run history: duration, files downloaded and errors per run.', null],
    ['.t-tab[data-tab="edit"]', null, 'Change the task\'s name, URLs, schedule, cookies and options.', null],
    ['#ckToggle', null, 'Show or hide the list of URLs/galleries from the latest run.', null],
    ['.ck-det', null, 'Show what happened with this gallery: files saved, packed .cbz, skips, rate-limit waits, errors, times.', null],
    ['#ckMore', null, 'Show every URL of the run, not only the latest few.', null],
    ['#donutCard', null, 'All URLs of this task: Completed, In progress, Broken (had errors) and Not started yet. Hover a part or a legend line for the exact numbers.', '<code>148 URLs left</code>'],
    ['#recentShow', null, 'Show or hide thumbnails of the most recently downloaded files. Remembered in this browser.', null],
    ['#statsRun', null, 'Pick which run to show: the current/last run, or an earlier saved report (the last 20 are kept).', null],
    ['.cp-toggle', null, 'Show or hide more ready-made gallery-dl options (go slow, retries, tags, cookies and more). Options that suit the sites in your URLs are marked Recommended.', null],
    ['.cp-btn', null, 'Add this option to the Command box (or remove it if it is already there).', null],
    ['#bLogToggle', null, 'Stop the log updating every second so you can read or copy it. Press again to resume.', null],
    ['#bRecentRefresh', null, 'Reload the thumbnails of recent downloads.', null],
    ['#bRun', null, 'Start the task now. Files already in its archive are skipped.', null],
    ['#fStop button', null, 'Stop the running download now. In ZIP/CBZ mode the half-downloaded gallery is removed automatically (with its archive entries), so the next run downloads it again cleanly.', null],
    ['#bPause', null, 'Pause / unpause. While paused, the task cannot run, by schedule or by Run. It does not stop a run in progress — use Stop for that.', null],
    ['#bRetry', null, 'Run the task again with only the URLs that had errors in its last run. Pages already downloaded are skipped.', '<code>Retry failed (3)</code> = 3 galleries had errors'],
    ['[data-art-reset], .draft-banner button', null, 'Put every field, tick box and attached file in this form back to a clean slate and delete the saved draft.', null],
    ['#bDlLogs', null, 'Download everything needed to troubleshoot this task as one .zip: a readable report (settings, versions, disk space, failed URLs with their errors, run history), full logs of this and earlier runs, timestamped DEBUG logs, the URL list and command, and gallery-dl.conf with passwords/tokens/cookies removed. Cookies are never included.', '<code>my-task-troubleshooting-20261127-0930.zip</code>'],
    ['#bDlLogTxt', null, 'Just the plain log of the latest run, as shown in the Logs tab.', '<code>my-task-logs.txt</code>'],
    ['#fDuplicate button', null, 'Make a copy of this task (URLs, command, schedule, cookies) with "copy" added to its name.', '<code>My task copy</code>'],
    ['#fClearLogs button', null, 'Erase this task\'s logs. Downloaded files are not touched.', null],
    ['#bDelArchive', null, 'Forget which files were downloaded. The next run will download everything again that is not already on disk.', null],
    ['#bDelCookies', null, 'Delete this task\'s cookies.txt (e.g. after it expires). Upload a new one on the Edit tab.', null],
    ['#fDelete button', null, 'Delete this task: its URL list, logs and archive. Your downloaded files are NOT deleted.', null],

    // ── Quick Download ───────────────────────────────────────────────────
    ['#oneTimeUrl', null, 'One URL to download right now with the global config. No task is created.', '<code>https://example.com/gallery/12345</code>'],
    ['button.btn-go', 'Download now', 'Start downloading the URL above.', null],
    ['#bOneTimeRecentRefresh', null, 'Reload the thumbnails of recent quick downloads.', null],
    ['a.btn', 'Download log', 'Save the quick-download log as a text file.', null],
    ['button', 'Clear log', 'Erase the quick-download log. Downloaded files are not touched.', null],
    ['#bOneTimeStop', null, 'Stop the quick download that is running.', null],

    // ── Config ───────────────────────────────────────────────────────────
    ['#aboutGdl', null, 'gallery-dl\'s project page on GitHub by Mike Fährmann (opens a new tab, needs internet).', null],
    ['#aboutSites', null, 'The full list of sites gallery-dl supports (opens a new tab, needs internet).', null],
    ['#tab-btn-about', null, 'Version, credits and licences.', null],
    ['#aboutOrigin', null, 'The original project this app is based on (opens a new tab, needs internet).', null],
    ['#aboutLicence', null, 'This app\'s licence text (opens a new tab).', null],
    ['#aboutOriginLicence', null, 'The original project\'s licence and copyright notice (opens a new tab).', null],
    ['#aboutNotices', null, 'Every bundled third-party component with its licence (opens a new tab).', null],
    ['#tab-btn-config', null, 'Edit the gallery-dl config and update tools.', null],
    ['#tab-btn-oauth', null, 'Log in to sites that need OAuth (DeviantArt, Reddit, Pixiv, Tumblr…). Not needed for most sites.', null],
    ['#tab-btn-scheduler', null, 'How many tasks may run at the same time.', null],
    ['#tab-btn-notify', null, 'Phone notifications (ntfy or Discord) when tasks finish, fail or a drive fills up.', null],
    ['#notifyNtfy', null, 'Your ntfy topic address. Install the ntfy app, subscribe to a hard-to-guess topic, paste its URL here.', '<code>https://ntfy.sh/my-downloads-7f3k9q</code>'],
    ['#notifyDiscord', null, 'A Discord channel webhook (Channel settings → Integrations → Webhooks → Copy URL).', '<code>https://discord.com/api/webhooks/123/abc</code>'],
    ['#nFinish', null, 'Send a message each time a task finishes successfully.', '<code>Finished: My task</code>'],
    ['#nFail', null, 'Send a message when a task ends with an error.', '<code>Failed: My task</code>'],
    ['#nLow', null, 'Send a message when tasks are stopped because their drive is nearly full.', null],
    ['#nAll', null, 'Send one message when the last running task finishes.', '<code>All Simple Site Rip tasks finished</code>'],
    ['button[value="notify_settings"]', null, 'Save the notification settings.', null],
    ['button[value="notify_test"]', null, 'Save, then send a test message so you can check it arrives.', null],
    ['#lowDiskGb', null, 'Free-space limit. Checked every minute: tasks whose download drive drops below it are stopped (half-finished gallery cleaned up) and paused. Tasks also refuse to start below it. 0 = off.', '<code>5</code>'],
    ['#tab-btn-backup', null, 'Download or restore a backup of tasks and config.', null],
    ['#config_text, #configEditor', null, 'Global gallery-dl settings (JSON) used by every task. Site sections go under <code>"extractor"</code>.', '<code>"example": { "sleep-request": "1.0-2.0" }</code>'],
    ['button[name="action"][value="save"]', null, 'Save the config. Invalid JSON is rejected and the error line is highlighted.', null],
    ['button[name="action"][value="reset"]', null, 'Replace your whole config with gallery-dl\'s example config from GitHub. Your own settings (e.g. site sections you added) are lost — no backup is made.', null],
    ['#btnCheckToolUpdate', null, 'Check PyPI for newer gallery-dl / yt-dlp versions.', '<code>gallery-dl 1.32.21 → 1.33.0</code>'],
    ['#toolUpdateButtons button', null, 'Install this update now. Running tasks keep the old version until they finish.', null],
    ['#btnCheckUpdate', null, 'Compare your config with gallery-dl\'s example and list new options for the sites you have configured.', null],
    ['#btnApplyUpdate', null, 'Save a timestamped backup of your config, then add the missing options. Your existing values are kept.', null],
    ['#taskConcurrentMax', null, 'Maximum tasks downloading at the same time (1–50). More is faster but more likely to be rate-limited.', '<code>16</code>'],
    ['form[action$="#tabScheduler"] button[type="submit"]', null, 'Save this setting. Takes effect immediately.', null],
    ['#bkSelectAll', null, 'Tick every task for the backup.', null],
    ['#bkDeselectAll', null, 'Untick every task.', null],
    ['.bk-task-cb', null, 'Include this task (URLs, command, schedule, logs, archive) in the backup.', null],
    ['#bkIncludeConfig', null, 'Also include gallery-dl.conf in the backup.', null],
    ['#backupForm button[type="submit"]', null, 'Download a .zip of the ticked tasks. Downloaded files are not included.', '<code>simple-site-rip-backup-2026-11-27.zip</code>'],
    ['input[name="backup_zip"]', null, 'Pick a backup .zip made with "Download backup".', '<code>simple-site-rip-backup-2026-11-27.zip</code>'],
    ['form[enctype="multipart/form-data"] button.btn-caution', 'Restore', 'Restore the chosen backup. Task folders are merged and files with the same name are overwritten.', null],

    // ── OAuth ────────────────────────────────────────────────────────────
    ['.ot-item', null, 'Select this task to log it in. "Setup needed" means it has no saved login yet.', null],
    ['#btnOauthStart', null, 'Start the login. An authorization link appears in the Output box — open it and approve.', null],
    ['#btnOauthStop', null, 'Cancel the login that is in progress.', null],
    ['#btnOauthReset', null, 'Forget the saved login for this site and start over.', null],
    ['#opPaste', null, 'After approving, your browser lands on a page that fails to load. Copy its full address and paste it here.', '<code>http://localhost:6414/?code=abc123&amp;state=xyz</code>'],
    ['#btnOauthPaste', null, 'Send the pasted code to gallery-dl to finish logging in.', null],
    ['a.btn', 'Go to Tasks', 'Open the Tasks page to set an OAuth site on a task.', null],

  ];

  function on() { return localStorage.getItem(KEY) !== 'off'; }

  function textOf(el) { return (el.textContent || el.value || '').replace(/\s+/g, ' ').trim(); }

  function html(what, ex) {
    return '<div class="hx-what">' + what + '</div>' +
      (ex ? '<div class="hx-ex"><span>Example:</span> ' + ex + '</div>' : '');
  }

  // An element that has a <label for=id> gets the same tip on the label.
  function labelFor(el) {
    if (!el.id) return null;
    try { return document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); } catch (e) { return null; }
  }

  function attach(el, content) {
    if (el.dataset.hxDone) return;
    el.dataset.hxDone = '1';
    if (el.hasAttribute('title')) { el.setAttribute('data-hx-oldtitle', el.title); el.removeAttribute('title'); }
    var target = el;
    new bootstrap.Tooltip(target, {
      title: content, html: true, placement: 'auto', trigger: 'manual',
      container: 'body', customClass: 'hx-tip', delay: { show: 350, hide: 80 },
      fallbackPlacements: ['top', 'bottom', 'right', 'left'],
    });
    wire(target);
  }

  var showTimer = null, holdTimer = null, longPressed = false;

  function wire(el) {
    var tip = function () { return bootstrap.Tooltip.getInstance(el); };
    el.addEventListener('mouseenter', function () {
      if (!on()) return;
      clearTimeout(showTimer);
      showTimer = setTimeout(function () { var t = tip(); if (t) t.show(); }, 350);
    });
    el.addEventListener('mouseleave', function () { clearTimeout(showTimer); var t = tip(); if (t) t.hide(); });
    el.addEventListener('focusin', function () {
      if (!on() || !el.matches(':focus-visible')) return;
      var t = tip(); if (t) t.show();
    });
    el.addEventListener('focusout', function () { var t = tip(); if (t) t.hide(); });
    el.addEventListener('click', function () { var t = tip(); if (t) t.hide(); });
    el.addEventListener('input', function () { var t = tip(); if (t) t.hide(); });
    // Phones: press and hold ~0.5 s to see the tip without pressing the button.
    el.addEventListener('touchstart', function () {
      if (!on()) return;
      longPressed = false;
      clearTimeout(holdTimer);
      holdTimer = setTimeout(function () {
        longPressed = true;
        var t = tip(); if (t) { t.show(); setTimeout(function () { t.hide(); }, 5000); }
      }, 500);
    }, { passive: true });
    el.addEventListener('touchmove', function () { clearTimeout(holdTimer); }, { passive: true });
    el.addEventListener('touchend', function (e) {
      clearTimeout(holdTimer);
      if (longPressed) { e.preventDefault(); longPressed = false; }
    });
    el.addEventListener('contextmenu', function (e) { if (longPressed) e.preventDefault(); });
  }

  function apply(root) {
    if (typeof bootstrap === 'undefined') return;
    H.forEach(function (h) {
      var nodes;
      try { nodes = (root || document).querySelectorAll(h[0]); } catch (e) { return; }
      nodes.forEach(function (el) {
        if (h[1] && textOf(el).indexOf(h[1]) === -1) return;
        var c = html(h[2], h[3]);
        attach(el, c);
        var lab = labelFor(el);
        if (lab) attach(lab, c);
      });
    });
  }

  function addToggle() {
    var nav = document.querySelector('.navbar-nav.ms-auto');
    if (!nav || document.getElementById('helpToggle')) return;
    var li = document.createElement('li');
    li.className = 'nav-item d-flex align-items-center';
    li.innerHTML = '<label id="helpToggleWrap" class="hx-toggle" aria-label="Help tips">' +
      '<input type="checkbox" id="helpToggle"><span>?</span> Tips</label>';
    nav.insertBefore(li, nav.lastElementChild);
    var cb = li.querySelector('input');
    cb.checked = on();
    cb.addEventListener('change', function () {
      localStorage.setItem(KEY, cb.checked ? 'on' : 'off');
      if (!cb.checked) document.querySelectorAll('.hx-tip').forEach(function (t) { t.remove(); });
    });
  }

  var pending = false;
  function schedule() {
    if (pending) return;
    pending = true;
    setTimeout(function () { pending = false; apply(document); }, 250);
  }

  document.addEventListener('DOMContentLoaded', function () {
    addToggle();
    apply(document);
    new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
  });
})();
