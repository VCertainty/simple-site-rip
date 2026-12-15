# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Video & audio tasks: the optional helper programs (ffmpeg, deno), the video settings, which links are
videos, and the extra gallery-dl options a video task runs with.

How video downloads work: gallery-dl hands links it has no extractor of its own for to yt-dlp (its "ytdl"
extractor). yt-dlp needs two helpers that are not part of this download:
  - ffmpeg joins a site's separate video and audio streams (needed for HD) and converts audio to MP3.
  - deno is a JavaScript runtime; some sites (YouTube) need one to list their video formats.
"Install video tools" fetches both from their official GitHub releases into the app folder (portable,
nothing is installed on Windows) and checks each file's SHA-256 checksum against the one GitHub publishes.
"""
import hashlib
import json
import os
import re
import shutil
import threading
import urllib.request
import zipfile

from .common import APP_NAME, APP_ROOT, CONFIG_ROOT, _expand_root, _to_portable, log, read_text, write_text
from .messages import _add_message

VIDEO_TOOLS_DIR = os.path.join(APP_ROOT, "video-tools")
FFMPEG_DIR = os.path.join(VIDEO_TOOLS_DIR, "ffmpeg")          # ffmpeg.exe, ffprobe.exe and their DLLs
DENO_EXE = os.path.join(VIDEO_TOOLS_DIR, "deno", "deno.exe")
FFMPEG_EXE = os.path.join(FFMPEG_DIR, "ffmpeg.exe")
# Official releases only. ffmpeg: the builds the yt-dlp project makes for yt-dlp (ffmpeg.org itself
# publishes no Windows builds). The "shared" build is used: about 90 MB instead of 200 MB.
_TOOLS = {
    "ffmpeg": {"api": "https://api.github.com/repos/yt-dlp/FFmpeg-Builds/releases/latest",
               "asset": "ffmpeg-master-latest-win64-gpl-shared.zip"},
    "deno": {"api": "https://api.github.com/repos/denoland/deno/releases/latest",
             "asset": "deno-x86_64-pc-windows-msvc.zip"},
}
_VIDEO_TOOLS_JOB = {"running": False, "step": "", "error": "", "done": False}

VIDEO_FILE = os.path.join(CONFIG_ROOT, "video.json")
# folder: where video & audio tasks download to. jellyfin_files: also write the info files (.nfo) and pictures
# Jellyfin and Kodi read, for a "Shows" library pointed at that folder.
_VIDEO_DEFAULTS = {"folder": "%APPDIR%/videos", "jellyfin_files": False}
VIDEO_QUALITIES = ("best", "2160", "1440", "1080", "720", "480")
VIDEO_MODES = ("both", "video", "audio")                     # video with sound, video only, audio only (MP3)
# Sound quality, for "video with sound" and "audio only". Audio only converts to MP3 at these bitrates;
# "lossless" keeps the site's own audio untouched (FLAC/ALAC/WAV when the site has it, otherwise its original
# file, e.g. Opus or M4A), since converting can only lose quality. A video's sound is never converted: the level
# picks which of the site's audio streams to use, the closest one at or under these bitrates.
AUDIO_LEVELS = ("low", "medium", "high", "lossless")
AUDIO_MP3_KBPS = {"low": 128, "medium": 192, "high": 320}
AUDIO_VIDEO_KBPS = {"low": 64, "medium": 160}                 # high / lossless: the best stream the site has
TASK_VIDEO_DEFAULTS = {
    "quality": "1080", "mode": "both", "audio": "medium", "playlist": True,
    "subtitles": False, "sub_langs": "en", "auto_subs": False,   # subtitle languages; the site's automatic ones too
    "sponsor_marks": True,      # mark sponsor reads, intros etc. as chapters (SponsorBlock) - nothing is cut
    "split_chapters": False,    # audio only: one file per chapter (a full album uploaded as one video), videofiles.py
    "normalize": False,         # audio only (MP3): even out loudness so tracks play at a similar volume
    # Playlists and channels only (a single video link is always downloaded):
    "skip_shorts": True, "skip_live": False, "min_minutes": 0, "after_date": "", "keep_newest": 0,
}
_LANGS_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$")   # a language code such as en, ja, pt-BR
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VIDEO_FRAGMENTS_AT_ONCE = 4               # pieces of one video downloaded in parallel (yt-dlp -N)
PLAYLISTS_FILE = "playlists.json"        # in the task folder: each playlist's folder and its videos, in order
VIDEO_RUN_INPUT = "video_run_urls.txt"    # in the task folder: the URL list a video run actually reads


# ── Settings ────────────────────────────────────────────────────────────────────
def _video_settings() -> dict:
    """config/video.json merged over the defaults."""
    s = dict(_VIDEO_DEFAULTS)
    try:
        s.update(json.loads(read_text(VIDEO_FILE) or "{}"))
    except ValueError:
        pass
    return s


def _video_folder() -> str:
    """The folder video & audio tasks download to, as stored (may contain %APPDIR%)."""
    return _video_settings().get("folder") or _VIDEO_DEFAULTS["folder"]


def _task_kind(task_folder: str) -> str:
    """'video' for a video & audio task, else 'reading' (every task made before 1.6 is a reading task)."""
    return "video" if read_text(os.path.join(task_folder, "kind.txt")).strip() == "video" else "reading"


def _task_video_options(task_folder: str) -> dict:
    """A video task's options (quality, mode, subtitles, playlist) from its video.json."""
    opts = dict(TASK_VIDEO_DEFAULTS)
    try:
        saved = json.loads(read_text(os.path.join(task_folder, "video.json")) or "{}")
    except ValueError:
        saved = {}
    if "mode" not in saved and saved.get("audio_only"):   # tasks saved before "mode" had an audio_only switch
        saved["mode"] = "audio"
    saved.pop("audio_only", None)
    opts.update(saved)
    if opts.get("mode") not in VIDEO_MODES:
        opts["mode"] = TASK_VIDEO_DEFAULTS["mode"]
    if str(opts.get("quality")) not in VIDEO_QUALITIES:
        opts["quality"] = TASK_VIDEO_DEFAULTS["quality"]
    if opts.get("audio") not in AUDIO_LEVELS:
        opts["audio"] = TASK_VIDEO_DEFAULTS["audio"]
    opts["sub_langs"] = _clean_langs(opts.get("sub_langs"))
    opts["min_minutes"] = _clamp_int(opts.get("min_minutes"), 0, 600)
    opts["keep_newest"] = _clamp_int(opts.get("keep_newest"), 0, 10000)
    if not _DATE_RE.match(str(opts.get("after_date") or "")):
        opts["after_date"] = ""
    return opts


def _clean_langs(text) -> str:
    """Subtitle languages as 'en,ja': only valid-looking codes are kept; none valid gives 'en'."""
    codes = [c.strip() for c in str(text or "").replace(" ", ",").split(",")]
    return ",".join(c for c in codes if _LANGS_RE.match(c)) or "en"


def _clamp_int(value, low: int, high: int) -> int:
    """value as a whole number between low and high (low when it isn't a number)."""
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return low


def _clean_video_options(form) -> dict:
    """Video options from a submitted task form, limited to the allowed values."""
    quality = form.get("video_quality", TASK_VIDEO_DEFAULTS["quality"])
    mode = form.get("video_mode", TASK_VIDEO_DEFAULTS["mode"])
    audio = form.get("video_audio", TASK_VIDEO_DEFAULTS["audio"])
    return {"quality": quality if quality in VIDEO_QUALITIES else TASK_VIDEO_DEFAULTS["quality"],
            "mode": mode if mode in VIDEO_MODES else TASK_VIDEO_DEFAULTS["mode"],
            "audio": audio if audio in AUDIO_LEVELS else TASK_VIDEO_DEFAULTS["audio"],
            "subtitles": form.get("video_subtitles") == "1",
            "sub_langs": _clean_langs(form.get("video_sub_langs")),
            "auto_subs": form.get("video_auto_subs") == "1",
            "sponsor_marks": form.get("video_sponsor_marks") == "1",
            "split_chapters": form.get("video_split_chapters") == "1",
            "normalize": form.get("video_normalize") == "1",
            "skip_shorts": form.get("video_skip_shorts") == "1",
            "skip_live": form.get("video_skip_live") == "1",
            "min_minutes": _clamp_int(form.get("video_min_minutes"), 0, 600),
            "after_date": form.get("video_after_date", "") if _DATE_RE.match(form.get("video_after_date", "")) else "",
            "keep_newest": _clamp_int(form.get("video_keep_newest"), 0, 10000),
            "playlist": form.get("video_playlist") == "1"}


# ── Which links are videos ──────────────────────────────────────────────────────
_YTDL_CLASSES = []
_YTDL_LOCK = threading.Lock()


def _is_video_url(url: str) -> bool:
    """True when gallery-dl has no extractor of its own for the link but yt-dlp knows the site
    (its catch-all 'Generic' extractor doesn't count). Used to pre-select the task type."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        return False
    from gallery_dl import extractor as gdl_extractor
    try:
        if gdl_extractor.find(url) is not None:
            return False
    except Exception:   # some gallery-dl extractors raise while matching odd links
        return False
    with _YTDL_LOCK:   # building yt-dlp's list of ~1,800 site classes takes about a second, so keep it
        if not _YTDL_CLASSES:
            from yt_dlp.extractor import gen_extractor_classes
            _YTDL_CLASSES.extend(ie for ie in gen_extractor_classes() if ie.ie_key() != "Generic")
    return any(ie.suitable(url) for ie in _YTDL_CLASSES)


# ── Options a video task runs with ──────────────────────────────────────────────
def _ytdlp_args(opts: dict) -> list:
    """yt-dlp command-line arguments for a video task's options (quality, mode, subtitles, playlist)."""
    args = ["--ignore-errors",                     # one broken video must not stop the rest of a playlist
            # Sites that stream a video in small pieces (HLS/DASH): fetch 4 pieces at once. 4 is a common safe
            # number - faster on a fast line without looking like a flood to the site.
            "--concurrent-fragments", str(VIDEO_FRAGMENTS_AT_ONCE)]
    if not opts.get("playlist", True):
        args.append("--no-playlist")               # a video link that is part of a playlist: just that video
    if os.path.exists(FFMPEG_EXE):
        # Title, artist, date and description as tags, the video's picture as cover art, and its chapters.
        # (All need ffmpeg; without it yt-dlp would stop with an error.)
        args += ["--ffmpeg-location", FFMPEG_DIR,
                 "--embed-metadata", "--embed-thumbnail", "--convert-thumbnails", "jpg", "--embed-chapters"]
        if opts.get("sponsor_marks", True) and not (opts.get("mode") == "audio" and opts.get("split_chapters")):
            # (not when splitting audio into tracks: each marked segment would become a "track" of its own)
            # SponsorBlock (a shared, volunteer list of video segments) marks sponsor reads, intros, outros,
            # self-promotion and "like and subscribe" parts as chapters, so a player can skip them. Nothing is cut.
            args += ["--sponsorblock-mark", "all"]
    level = opts.get("audio", TASK_VIDEO_DEFAULTS["audio"])
    if opts.get("mode") == "audio":
        if level == "lossless":   # keep the site's best audio as-is; "acodec" sorts FLAC/ALAC/WAV first
            args += ["-f", "ba/b", "-S", "acodec,abr", "-x", "--audio-format", "best"]
        else:
            args += ["-f", "ba/b", "-S", "abr", "-x", "--audio-format", "mp3",
                     "--audio-quality", f"{AUDIO_MP3_KBPS[level]}K"]
            if opts.get("normalize"):
                # EBU R128 loudness evening-out to -14 LUFS, the level music streaming services play at
                args += ["--postprocessor-args", "ExtractAudio:-af loudnorm=I=-14:TP=-1.5:LRA=11"]
    else:
        # Highest resolution up to the cap; at equal resolution prefer H.264 video in MP4, which every device
        # and media server can play (and decode in hardware). ffmpeg joins video + audio. "bv+ba" (not "bv*")
        # so a low-resolution file that already has sound isn't picked as the video and given a second sound track.
        sort = "vcodec:h264,"
        if opts.get("quality") != "best":
            sort = f"res:{opts.get('quality')}," + sort
        if opts.get("mode") == "video":   # the picture only: a video-only stream, no sound track
            args += ["-f", "bv", "-S", sort + "ext:mp4", "--remux-video", "mp4"]
        elif level == "lossless":   # lossless sound if the site has it; MKV when MP4 can't hold that audio
            args += ["-f", "bv+ba/b", "-S", sort + "acodec,abr,ext:mp4", "--merge-output-format", "mp4/mkv"]
        else:
            # AAC sound first: gallery-dl saves MP4 video + any other audio (e.g. Opus) as MKV, whatever is asked.
            # Then low/medium: the closest AAC stream at or under the bitrate; high: the highest-bitrate one.
            abr = f"abr:{AUDIO_VIDEO_KBPS[level]}" if level in AUDIO_VIDEO_KBPS else "abr"
            args += ["-f", "bv+ba/b", "-S", sort + f"acodec:aac,{abr},ext:mp4:m4a", "--merge-output-format", "mp4"]
        if opts.get("subtitles"):
            # "en.*" also matches regional variants such as en-US and en-GB
            langs = ",".join(f"{c}.*" for c in _clean_langs(opts.get("sub_langs")).split(","))
            args += ["--write-subs", "--sub-langs", langs, "--embed-subs"]
            if opts.get("auto_subs"):
                args += ["--write-auto-subs"]   # the site's automatic (speech-recognised) subtitles too
        if opts.get("jellyfin"):
            # Kept next to each video, then turned into Jellyfin/Kodi files after the run (videofiles.py).
            args += ["--write-info-json", "--write-thumbnail"]
    return args


def _ytdlp_raw_options() -> dict:
    """yt-dlp settings gallery-dl doesn't translate from command-line arguments, passed as-is."""
    raw = {}
    if os.path.exists(DENO_EXE):
        raw["js_runtimes"] = {"deno": {"path": DENO_EXE}}
    return raw


# gallery-dl's output when it runs behind a pipe (as in SSR) drops download progress. This "custom" output
# mode prints the same skip ("# path") and done ("path") lines as the pipe mode, plus a "[progress] 42% ..."
# line each time yt-dlp reports progress. {0} = bytes so far, {1} = speed, {2} = total size, {3} = percent.
# Progress without a known total ("progress") has no percentage: it gets a "-%" line that the log reader drops.
# (It can't be "": gallery-dl then falls back to a terminal-style line without a line ending.)
# logparse._pump_output keeps one progress line per whole percent and drops the rest.
PROGRESS_OUTPUT = {"start": "", "skip": "# {}\n", "success": "{}\n", "progress": "[progress] -% {0}B at {1}B/s\n",
                   "progress-total": "[progress] {3}% {0}B of {2}B at {1}B/s\n"}


def _video_gdl_args(task_folder: str) -> list:
    """gallery-dl options added to a video task's command at run time. Kept out of command.txt so changing
    a task's options needs no command edit."""
    opts = _task_video_options(task_folder)
    opts["jellyfin"] = bool(_video_settings().get("jellyfin_files"))   # a setting for the whole video folder
    # Progress lines only for tasks: their log goes through _pump_output's 1% filter, Quick Download's doesn't.
    # shorten=false: with shortening on, the custom mode cuts paths to the (unknown, 80-column) terminal width.
    progress = ["-o", "output.mode=" + json.dumps(PROGRESS_OUTPUT), "-o", "output.shorten=false"]
    return _video_gdl_args_for(opts, _task_dir_name(task_folder)) + progress


def _video_gdl_args_for(opts: dict, dir_name: str) -> list:
    """gallery-dl options for video links: send them to yt-dlp with these options, saving into
    <download folder>/<dir_name>/ (one folder per task, so a playlist or channel task gets its own folder)."""
    ytdlp = []
    # gallery-dl reads yt-dlp settings in two places: when listing a link's videos (extractor) and, for
    # some playlist entries, again when downloading (downloader). Both get the same settings.
    for where in ("extractor", "downloader"):
        ytdlp += ["-o", f"{where}.ytdl.cmdline-args=" + json.dumps(_ytdlp_args(opts)),
                  "-o", f"{where}.ytdl.raw-options=" + json.dumps(_ytdlp_raw_options())]
    return ["-o", "extractor.ytdl.enabled=true",
            "-o", "extractor.ytdl.generic=false",          # pages yt-dlp doesn't know stay with gallery-dl
            *ytdlp,
            "-o", "extractor.ytdl.directory=" + json.dumps([dir_name]),
            "-o", "extractor.ytdl.filename=" + json.dumps(_filename_format(opts))]


def _filename_format(opts: dict) -> str:
    """gallery-dl file name pattern. Videos start with their upload date (2026-12-01 Title [id].mp4) so they sort
    by date and Jellyfin reads it as the air date; music keeps just the title. The [id] lets SSR find a file again.
    '?/ /' adds the space only when there is a date; 'D%Y%m%d/%Y-%m-%d' turns 20261201 into 2026-12-01."""
    name = "{title[:150]} [{id}].{extension}"
    return name if opts.get("mode") == "audio" else "{upload_date:?/ /D%Y%m%d/%Y-%m-%d}" + name


def _task_dir_name(task_folder: str) -> str:
    """The task's name, made safe for a folder name."""
    return _safe_name(read_text(os.path.join(task_folder, "name.txt")).strip() or os.path.basename(task_folder))


def _safe_name(name: str, fallback: str = "Videos") -> str:
    """Text made safe for a Windows file or folder name (no <>:"/\\|?* or control characters, no trailing dot)."""
    name = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name)[:120]
    return name.strip(" .") or fallback


# ── Playlists: their own folder and a VLC playlist file ─────────────────────────
# gallery-dl hands each playlist video to yt-dlp separately, so a video no longer knows which playlist it
# came from. So before a run each link is asked once (quickly, without downloading) whether it is a
# playlist. A playlist link gets its own folder through gallery-dl's per-link options, and its video ids
# are kept in order, so after the run a .m3u8 playlist file can list the downloaded files in that order.
class _QuietLog:
    """A logger that keeps yt-dlp's playlist check out of the console."""

    def debug(self, msg):
        """Ignore."""

    def info(self, msg):
        """Ignore."""

    def warning(self, msg):
        """Ignore."""

    def error(self, msg):
        """Ignore."""


def _probe_playlist(url: str, cookies: str = "") -> dict:
    """{'title', 'ids', 'urls'} for a playlist or channel link (asked of yt-dlp without downloading), else {}.
    A channel is a list of lists (its Videos, Live and Shorts); they are flattened into one list in that order."""
    from yt_dlp import YoutubeDL
    params = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
              "socket_timeout": 20, "logger": _QuietLog()}
    if os.path.exists(DENO_EXE):
        params["js_runtimes"] = {"deno": {"path": DENO_EXE}}
    if cookies and os.path.exists(cookies):
        params["cookiefile"] = cookies
    try:
        with YoutubeDL(params) as ydl:
            info = ydl.extract_info(url, download=False) or {}
    except Exception as exc:   # yt-dlp raises many kinds; a failed check just means "treat it as one video"
        log.info("Playlist check failed for %s: %s", url, exc)
        return {}
    if info.get("_type") != "playlist":
        return {}
    ids, urls = [], []
    _flatten_entries(info.get("entries"), ids, urls)
    return {"title": info.get("title") or info.get("id") or "Playlist", "ids": ids, "urls": urls}


def _flatten_entries(entries, ids: list, urls: list) -> None:
    """Collect the video ids and links of a playlist listing, going into nested lists."""
    for e in entries or []:
        if not e:
            continue
        if e.get("entries") is not None:
            _flatten_entries(e["entries"], ids, urls)
        elif e.get("id") and e.get("id") not in ids:
            ids.append(e["id"])
            urls.append(e.get("url") or e.get("webpage_url") or "")


def _playlist_filter(opts: dict) -> str:
    """A gallery-dl filter (a Python expression over each video's details) for the playlist options, or ''.
    gallery-dl skips a video the filter rejects. (yt-dlp's own --match-filter can't be used: gallery-dl
    stops with an error when yt-dlp skips a video.) Missing details (another site) never reject a video."""
    conds = []
    get = "locals().get"   # inside the filter, locals() holds the video's details
    if opts.get("skip_shorts"):
        conds.append(f"{get}('media_type') != 'short'")
    if opts.get("skip_live"):
        conds.append(f"{get}('media_type') != 'livestream'")
    if opts.get("min_minutes"):
        conds.append(f"({get}('duration') or 10**9) >= {int(opts['min_minutes']) * 60}")
    if opts.get("after_date"):
        conds.append(f"str({get}('upload_date') or '99999999') >= '{opts['after_date'].replace('-', '')}'")
    return " and ".join(conds)


def _video_run_input(task_folder: str, urls_file: str) -> str:
    """Write the URL list a video run reads (VIDEO_RUN_INPUT), giving each playlist link its own folder, and
    record the playlists in PLAYLISTS_FILE. Returns the file name to pass to --input-file."""
    p = lambda n: os.path.join(task_folder, n)
    opts = _task_video_options(task_folder)
    task_dir = _task_dir_name(task_folder)
    lines, playlists, used = [], [], set()
    flt = _playlist_filter(opts)
    for url in read_text(p(urls_file)).splitlines():
        url = url.strip()
        if not url or url.startswith("#"):
            continue
        found = _probe_playlist(url, p("cookies.txt")) if opts.get("playlist", True) else {}
        if found:
            folder = name = _safe_name(found["title"], "Playlist")
            n = 2
            while folder.lower() in used:   # two playlists with the same title get "Title (2)"
                folder, n = f"{name} ({n})", n + 1
            used.add(folder.lower())
            # A "-key=value" line applies to the next link only (gallery-dl's input-file syntax).
            per_link = ["-extractor.ytdl.directory=" + json.dumps([task_dir, folder])]
            if flt:
                per_link.append("-extractor.ytdl.image-filter=" + json.dumps(flt))
            entry = {"url": url, "title": found["title"], "folder": [task_dir, folder], "ids": found["ids"]}
            keep = opts.get("keep_newest") or 0
            links = [u for u in found["urls"][:keep] if u] if keep else []
            if links:
                # Keep only the newest N: a channel lists newest first, so only its first N videos are fetched,
                # each as its own link; older ones already on disk are removed after the run (videofiles.py).
                entry["keep"] = keep
                for link in links:
                    lines += per_link + [link]
            else:
                lines += per_link + [url]
            playlists.append(entry)
            continue
        lines.append(url)
    write_text(p(VIDEO_RUN_INPUT), "\n".join(lines) + "\n")
    write_text(p(PLAYLISTS_FILE), json.dumps(playlists, indent=1, ensure_ascii=False))
    return VIDEO_RUN_INPUT


# ── Install / update / remove the helper programs ───────────────────────────────
def _video_tools_state() -> dict:
    """Whether ffmpeg and deno are installed, their versions, and the install job's progress."""
    versions = {}
    try:
        versions = json.loads(read_text(os.path.join(VIDEO_TOOLS_DIR, "versions.json")) or "{}")
    except ValueError:
        pass
    return {"ffmpeg": os.path.exists(FFMPEG_EXE), "deno": os.path.exists(DENO_EXE),
            "installed": os.path.exists(FFMPEG_EXE) and os.path.exists(DENO_EXE),
            "versions": versions, "folder": _to_portable(VIDEO_TOOLS_DIR.replace("\\", "/")),
            "job": dict(_VIDEO_TOOLS_JOB)}


def _download_checked(name: str, job: dict) -> tuple:
    """Download one tool's official release zip into cache/ and check its SHA-256 against GitHub's.
    Returns (zip path, version)."""
    spec = _TOOLS[name]
    req = urllib.request.Request(spec["api"], headers={"User-Agent": APP_NAME, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rel = json.load(r)
    asset = next((a for a in rel.get("assets", []) if a.get("name") == spec["asset"]), None)
    if not asset:
        raise RuntimeError(f"The {name} release has no {spec['asset']} - try again later.")
    digest = (asset.get("digest") or "").split(":", 1)[-1].lower()
    if not digest:
        raise RuntimeError(f"GitHub published no checksum for {name} - not installed.")
    tmp = os.path.join(APP_ROOT, "cache", spec["asset"])
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    h, got, size = hashlib.sha256(), 0, asset.get("size") or 0
    with urllib.request.urlopen(urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": APP_NAME}),
                                timeout=60) as r, open(tmp, "wb") as f:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            job["step"] = f"Downloading {name}… {got / 1e6:.0f} of {size / 1e6:.0f} MB"
    if h.hexdigest() != digest:
        os.remove(tmp)
        raise RuntimeError(f"The {name} download's checksum doesn't match the one GitHub publishes - not installed.")
    version = rel.get("tag_name", "")
    if version == "latest":   # the ffmpeg builds use one rolling "latest" release: show its date instead
        version = "build " + rel.get("published_at", "")[:10]
    return tmp, version


def _unzip_exes(zip_path: str, dest: str) -> None:
    """Unpack only the .exe and .dll files of a release zip, flat into dest (replacing what was there)."""
    staging = dest + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            base = os.path.basename(info.filename)
            if base.lower().endswith((".exe", ".dll")) and not info.is_dir():
                with z.open(info) as src, open(os.path.join(staging, base), "wb") as out:
                    shutil.copyfileobj(src, out)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(staging, dest)


def _video_tools_install() -> None:
    """Background job for 'Install video tools': fetch, check and unpack ffmpeg and deno. Progress is in
    _VIDEO_TOOLS_JOB; the result also goes to the message bell."""
    job = _VIDEO_TOOLS_JOB
    job.update(running=True, step="Finding the latest releases…", error="", done=False)
    try:
        if os.name != "nt":
            raise RuntimeError("The one-click install is for Windows. Install ffmpeg and deno with your package manager.")
        versions = {}
        for name, dest in (("ffmpeg", FFMPEG_DIR), ("deno", os.path.dirname(DENO_EXE))):
            zip_path, versions[name] = _download_checked(name, job)
            job["step"] = f"Unpacking {name}…"
            _unzip_exes(zip_path, dest)
            os.remove(zip_path)
        write_text(os.path.join(VIDEO_TOOLS_DIR, "versions.json"), json.dumps(versions, indent=2))
        job.update(step="Video tools are ready.", done=True)
        _add_message("ok", "Video tools installed", f"ffmpeg {versions['ffmpeg']} and deno {versions['deno']} are in "
                     f"{_to_portable(VIDEO_TOOLS_DIR)}. Video & audio tasks can now download in HD.")
    except Exception as exc:   # a background job: report anything instead of dying silently
        log.warning("Video tools install failed", exc_info=True)
        job.update(error=str(exc) or exc.__class__.__name__, step="")
        _add_message("error", "Video tools install failed", str(exc))
    finally:
        job["running"] = False


def _video_tools_remove() -> None:
    """Delete the video-tools folder (ffmpeg and deno). Downloaded videos are not touched."""
    shutil.rmtree(VIDEO_TOOLS_DIR, ignore_errors=True)


def _save_video_folder(folder: str) -> str:
    """Save the video & audio download folder (made portable when inside the app folder). Returns ''
    or the problem."""
    folder = folder.strip().strip('"').replace("\\", "/")
    if not folder or not os.path.isabs(_expand_root(folder)):
        return "The video folder must be a full path, for example E:/Videos"
    try:
        os.makedirs(_expand_root(folder), exist_ok=True)
    except OSError as exc:
        return f"Can't use '{folder}': {exc}"
    s = _video_settings()
    s["folder"] = _to_portable(folder)
    write_text(VIDEO_FILE, json.dumps(s, indent=2))
    return ""


def _save_jellyfin_files(on: bool) -> None:
    """Switch the Jellyfin/Kodi info files for video tasks on or off."""
    s = _video_settings()
    s["jellyfin_files"] = bool(on)
    write_text(VIDEO_FILE, json.dumps(s, indent=2))
