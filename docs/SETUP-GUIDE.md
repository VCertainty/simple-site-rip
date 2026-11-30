# Setup guide - from zero to your first download

This guide assumes nothing. Follow the steps in order; each takes a minute or less.

**You need:** a Windows 10 or 11 PC and an internet connection.

---

## Step 1 - Download

1. Go to the project's **Releases** page (the "⬇ Download the latest version" link on the front page).
2. Under **Assets**, click the file named **`SimpleSiteRip-…-windows-x64.zip`**.
3. Your browser saves it to your **Downloads** folder.

## Step 2 - Unzip (extract)

1. Open your **Downloads** folder.
2. **Right-click** the zip file → **Extract All…**
3. Choose where it should live. Anywhere works - for example `C:\SimpleSiteRip`, your Desktop or a USB stick.
4. Click **Extract**. You now have a folder called **SimpleSiteRip**.

> Don't run it from inside the zip without extracting - Windows can't save anything there.

## Step 3 - Start it

1. Open the **SimpleSiteRip** folder.
2. **Double-click `Start Simple Site Rip.bat`.**
3. A black window opens (this is the program running - **leave it open**), and after a few seconds your
   web browser opens at **http://127.0.0.1:8088** showing Simple Site Rip.

### "Windows protected your PC"

Windows shows this for files it hasn't seen before. To continue: click **More info** → **Run anyway**.
You only have to do this once.

### The browser didn't open?

Open your browser yourself and type `http://127.0.0.1:8088` in the address bar.

## Step 4 - Your first download

1. Click **+ New** (top of the list on the left).
2. **Task name:** anything, e.g. `My first gallery`.
3. **URLs:** paste the address of a gallery or artist page, one per line.
   Not sure if a site works? See gallery-dl's [list of supported sites](https://github.com/mikf/gallery-dl/blob/master/docs/supportedsites.md).
4. Optional: open **Common options** under the Command box - options that suit your sites are marked *Recommended*.
   Click **+ Add** on the ones you want (for example *Remember what was downloaded*).
5. Click **Create task**.
6. Click **▶ Run**.

Watch the **Details** tab: each link gets a line with a ✓ when it's done, and the donut on the right
shows how much is left. Your files are in the **downloads** folder inside SimpleSiteRip
(or the folder you chose in *Download folder*).

## Step 5 - Stopping and starting again

- **To stop the program:** close the black window. Running downloads stop too - and continue by themselves the
  next time you start it (Config → Task Scheduler → *Resume tasks that were interrupted*).
- **To start again:** double-click `Start Simple Site Rip.bat` again. Your tasks are kept.
- **Re-running a task** only downloads what's new if *Remember what was downloaded* is ticked.

## Sites that need you to be logged in

Some galleries (favourites, bookmarks, private posts, sites with a "checking your browser" page) need your login:

- **Easiest:** Config → **OAuth** tab → *Import cookies from your browser*. Close your browser first,
  pick it, type the site (e.g. `example.com`), tick your task and click **Import cookies**.
- **Alternative:** install the browser extension **"Get cookies.txt LOCALLY"**, export cookies while logged in
  to the site, then attach the file in the task's **Cookies** field.

## Moving or removing it

- **Move it** (another drive, USB stick): close the black window, move the whole folder, start it again. Everything keeps working.
- **Remove it:** close the black window and delete the folder. Nothing else was installed.

## Optional extras

| What | Where |
|---|---|
| Run tasks automatically (e.g. every night) | Task → Edit → Schedule → *Recurring* |
| Get a phone message when tasks finish | Config → Notifications |
| Stop before the disk fills up | Config → Task Scheduler → *Stop when free space is below* |
| Start it when you sign in to Windows | Config → Task Scheduler → *Start with Windows* |
| Use it on your phone | open it from the phone (e.g. over [Tailscale](https://tailscale.com/)), then Share → *Add to Home Screen* |
| Send links from your browser or phone | Quick Download → *Send pages here in one tap* |
| Read your comics (also on your phone) | Config → **Library** → *Install Kavita* (see [Features](FEATURES.md#reading-on-your-phone-kavita)) |
| Protect it with a password | Config → **Security** |
| Run 2 copies at once | put another number (e.g. `8095`) in `config\port.txt` |

Stuck? See **[Troubleshooting](TROUBLESHOOTING.md)**.
