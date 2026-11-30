# Troubleshooting

**First step for any problem:** open the task → **Details** → **Download Logs (troubleshooting .zip)**.
`report.txt` inside explains what happened (failed links and their exact errors, settings, versions, disk space).
Passwords, tokens and cookies are removed, so the zip is safe to share when asking for help.

| Problem | What to do |
|---|---|
| **"Windows protected your PC"** | Click **More info → Run anyway**. Windows shows this for new files. |
| **The black window closes immediately** | To read the message: open the SimpleSiteRip folder, click the address bar, type `cmd` and press Enter, then type `"Start Simple Site Rip.bat"` and press Enter. The most common cause is running it from inside the zip - extract the zip first (Setup guide, Step 2). |
| **First start: "Setup did not finish"** (source download only) | Needs internet once. Check your connection / firewall and start again. Needs Windows 10 version 1803 or newer. |
| **Browser shows "can't reach this page"** | The black window must stay open. Wait a few seconds after starting. If another program uses port 8088, put another number (e.g. `8095`) in `config\port.txt`. |
| **"Unsupported URL"** in the log | gallery-dl doesn't know that site. Check the [supported sites](https://github.com/mikf/gallery-dl/blob/master/docs/supportedsites.md). You can add your own: see `config/extractors/README.md`. |
| **"403 Forbidden" / "Cloudflare challenge"** | The site checks your browser. Import cookies (Config → OAuth) from a browser where you opened the site, and set `"user-agent"` for that site in Config to your browser's exact user-agent. Cookies expire - re-import when it fails again. |
| **"429 Too Many Requests"** | The site is rate-limiting you. Add *Go slow* and *Wait 60 s when the site says too many requests* from **Advanced options** (under the Command box), and run fewer tasks at once (Config → Task Scheduler). |
| **Favourites / bookmarks / private galleries come back empty** | You need to be logged in: import cookies or use OAuth. |
| **Cookie import: "Browser is open and locks its cookie file"** | Close that browser completely (also from the system tray, and turn off Edge's *Startup boost*). |
| **Cookie import finds nothing although I'm logged in** | Your browser may delete cookies when it closes (a privacy setting), or (Chrome/Edge) uses encryption only the browser can read. Use the "Get cookies.txt LOCALLY" extension instead. |
| **A gallery is skipped but its files are missing** | The download archive remembers it. Use **Delete Archive** (re-downloads everything not on disk) or remove the gallery's entry by running once with *Don't skip existing*. |
| **Task stopped and paused by itself** | The low-disk stop kicked in (Config → Task Scheduler). Free up space, then **Unpause**. |
| **Very long titles fail on Windows** | Windows allows 255 characters per name. Add to the site's section in Config: `"directory": ["{category}", "{gallery_id} {title[:150]}"]` |
| **Schedules don't run** | The program must be running at that time (the black window open). Paused and archived tasks never run on their schedule. |
| **A task restarted by itself** | It wrote nothing to its log for the set minutes, so it was restarted (Config → Task Scheduler → *Restart a task stuck for*). The bell says when. Raise the minutes for sites with long waits, or set 0 to turn it off. |
| **Deleted a task by mistake** | Config → Backup & Restore → *Recently deleted* → **Restore** (within 30 days). |
| **Forgot the password** | Delete `config\password.txt` in the program folder and refresh the page. |
| **Kavita install failed** | The bell has the reason. It needs internet (GitHub) and about 400 MB free. Press **Install Kavita** again - a finished part is redone safely. |
| **"Port … is used by another program"** | Another Kavita (or other program) uses that port. Stop it, or change `"Port"` in `kavita\Kavita\config\appsettings.json` and press **Start**. |
| **New downloads don't show up in Kavita** | Check Config → Library (address + API key, then *Save & rescan now*). The Kavita library must point at the folder *above* your comics folder, and the task's *When finished, move to* must point into it. |
| **The bookmarklet / Shortcut opens the wrong address** | It uses the address the Quick Download page was opened with. Open that page from the same address you use on that device (e.g. your Tailscale address on the phone) and set it up again. |

## Getting help

Open an issue on the project's GitHub page and attach the troubleshooting zip (or paste `report.txt`).
Questions about a specific site's behaviour are often answered in gallery-dl's own
[issues](https://github.com/mikf/gallery-dl/issues) and [documentation](https://gdl-org.github.io/docs/).
