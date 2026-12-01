# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Video & audio tasks, after a run: tidy the files that came down.

In this order (each step only touches files in the task's own download folder):
  1. "Keep only the newest N": remove older videos of a playlist/channel that fell out of its newest N.
     Then, for audio tasks with "Split into tracks", each file with chapters is split into numbered tracks.
  2. Jellyfin/Kodi files (when switched on in Config > Video & audio): each video's details become a .nfo
     file and its picture "<video>-thumb.jpg"; the task folder gets tvshow.nfo and poster.jpg.
  3. A '<playlist>.m3u8' playlist file in each playlist folder, in playlist order (VLC, Jellyfin and most
     players open it).
Files are matched to videos by the "[<id>]" every video file name ends with (see videotools._filename_format).
"""
import json
import os
import shutil
import subprocess
from xml.sax.saxutils import escape

from .common import CREATE_NO_WINDOW, log, read_text, write_text
from .videotools import (FFMPEG_DIR, FFMPEG_EXE, PLAYLISTS_FILE, _safe_name, _task_dir_name, _task_video_options,
                         _video_settings)

_AUDIO_EXTS = (".mp3", ".m4a", ".opus", ".ogg", ".flac", ".wav", ".aac")
_MEDIA_EXTS = (".mp4", ".mkv", ".webm") + _AUDIO_EXTS


def _after_video_run(task_folder: str, download_root: str) -> None:
    """Run the after-run steps for a video task. One failing step doesn't stop the others."""
    playlists = _read_playlists(task_folder)
    opts = _task_video_options(task_folder)
    task_root = os.path.join(download_root, _task_dir_name(task_folder))
    for step, args in ((_prune_old_videos, (playlists, download_root)),
                       (_split_audio_tracks, (task_root,)),
                       (_write_jellyfin_files, (task_root,)),
                       (_write_vlc_playlists, (playlists, download_root))):
        if step is _write_jellyfin_files and (not _video_settings().get("jellyfin_files") or opts["mode"] == "audio"):
            continue   # Jellyfin files are for video; music libraries read the tags inside the files
        if step is _split_audio_tracks and not (opts["mode"] == "audio" and opts.get("split_chapters")):
            continue
        try:
            step(*args)
        except Exception:   # an odd file must not stop the other steps or the task's run report
            log.warning("Video after-run step %s failed for %s", step.__name__, task_folder, exc_info=True)


def _read_playlists(task_folder: str) -> list:
    """The playlists recorded before the run (videotools._video_run_input), or []."""
    try:
        return json.loads(read_text(os.path.join(task_folder, PLAYLISTS_FILE)) or "[]")
    except ValueError:
        return []


def _video_id(name: str) -> str:
    """The id in a file name like 'Title [abc123].mp4' or 'Title [abc123]-thumb.jpg' ('' if none)."""
    start, end = name.rfind("["), name.rfind("]")
    return name[start + 1:end] if 0 <= start < end else ""


# ── 1. Keep only the newest N ───────────────────────────────────────────────────
def _prune_old_videos(playlists: list, download_root: str) -> int:
    """Delete the files of videos past a playlist's newest N (its 'keep'). Only videos the playlist listed after
    position N are touched, never files SSR can't match to one. Returns how many files were removed."""
    removed = 0
    for pl in playlists:
        keep = pl.get("keep") or 0
        folder = os.path.join(download_root, *pl.get("folder", []))
        if not keep or not os.path.isdir(folder):
            continue
        old = set(pl.get("ids", [])[keep:])
        for f in os.listdir(folder):
            if _video_id(f) in old:   # the video, its side files (.nfo, -thumb.jpg) and a split-tracks folder
                path = os.path.join(folder, f)
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                removed += 1
    return removed


# ── Split audio into tracks ─────────────────────────────────────────────────────
# yt-dlp's own --split-chapters can't be used: gallery-dl replaces yt-dlp's file naming with one name, so every
# track would get the whole file's name. So SSR splits after the run, using the chapters yt-dlp embedded.
def _split_audio_tracks(task_root: str) -> int:
    """For each audio file with 2+ chapters under task_root, write its chapters as numbered tracks into a folder
    named after the file ('<file>/01 - <chapter>.mp3'), keeping tags and cover art. A file whose folder already
    exists was split on an earlier run and is skipped. Returns how many files were split."""
    split = 0
    for folder, _dirs, files in os.walk(task_root):
        for f in sorted(files):
            if not f.lower().endswith(_AUDIO_EXTS):
                continue
            src = os.path.join(folder, f)
            out_dir = os.path.splitext(src)[0]
            if os.path.isdir(out_dir):
                continue
            chapters = _chapters(src)
            if len(chapters) < 2:
                continue
            os.makedirs(out_dir)
            ext = os.path.splitext(f)[1]
            for n, ch in enumerate(chapters, 1):
                title = ch.get("tags", {}).get("title") or f"Track {n}"
                dest = os.path.join(out_dir, f"{n:02d} - {_safe_name(title, f'Track {n}')}{ext}")
                # The audio comes from the chapter's span; the cover picture (a single frame at the start) from a
                # second, unseeked read of the same file, or seeking would skip it. -c copy: no re-encoding.
                subprocess.run([FFMPEG_EXE, "-v", "error", "-y", "-ss", ch["start_time"], "-to", ch["end_time"],
                                "-i", src, "-i", src, "-map", "0:a", "-map", "1:v?", "-c", "copy",
                                "-map_chapters", "-1", "-metadata", f"title={title}",
                                "-metadata", f"track={n}/{len(chapters)}", dest],
                               check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            split += 1
    return split


def _chapters(path: str) -> list:
    """The chapters ffprobe finds in a media file ([] if none or ffprobe is missing)."""
    probe = os.path.join(FFMPEG_DIR, "ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not os.path.exists(probe):
        return []
    r = subprocess.run([probe, "-v", "error", "-show_chapters", "-of", "json", path],
                       capture_output=True, text=True, encoding="utf-8", creationflags=CREATE_NO_WINDOW)
    try:
        return json.loads(r.stdout or "{}").get("chapters", [])
    except ValueError:
        return []


# ── 2. Jellyfin / Kodi files ────────────────────────────────────────────────────
def _write_jellyfin_files(task_root: str) -> int:
    """Turn each '<video>.info.json' under task_root into '<video>.nfo' (then delete the .json), rename its
    picture to '<video>-thumb.jpg', and give the task folder tvshow.nfo + poster.jpg if it has none.
    Returns how many .nfo files were written."""
    if not os.path.isdir(task_root):
        return 0
    written, newest = 0, ("", "")   # (upload date, thumb path) of the newest video, for poster.jpg
    first_info = {}
    for folder, _dirs, files in os.walk(task_root):
        for f in sorted(files):
            if not f.endswith(".info.json"):
                continue
            base = f[:-len(".info.json")]
            path = os.path.join(folder, f)
            try:
                info = json.loads(read_text(path) or "{}")
            except ValueError:
                continue
            first_info = first_info or info
            write_text(os.path.join(folder, base + ".nfo"), _episode_nfo(info))
            os.remove(path)   # the details now live in the .nfo; the .json is large and unused
            written += 1
            thumb = os.path.join(folder, base + "-thumb.jpg")
            if os.path.exists(os.path.join(folder, base + ".jpg")) and not os.path.exists(thumb):
                os.replace(os.path.join(folder, base + ".jpg"), thumb)
            if os.path.exists(thumb) and str(info.get("upload_date") or "") >= newest[0]:
                newest = (str(info.get("upload_date") or ""), thumb)
    if first_info and not os.path.exists(os.path.join(task_root, "tvshow.nfo")):
        write_text(os.path.join(task_root, "tvshow.nfo"), _show_nfo(os.path.basename(task_root), first_info))
    if newest[1] and not os.path.exists(os.path.join(task_root, "poster.jpg")):
        shutil.copyfile(newest[1], os.path.join(task_root, "poster.jpg"))
    return written


def _date(upload_date) -> str:
    """'20261201' -> '2026-12-01' ('' when missing or malformed)."""
    d = str(upload_date or "")
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 and d.isdigit() else ""


def _episode_nfo(info: dict) -> str:
    """Jellyfin/Kodi episode details for one video, from yt-dlp's info."""
    tags = {"title": info.get("title"), "plot": (info.get("description") or "")[:5000],
            "aired": _date(info.get("upload_date")), "premiered": _date(info.get("upload_date")),
            "studio": info.get("channel") or info.get("uploader"),
            "runtime": str(round((info.get("duration") or 0) / 60)) if info.get("duration") else ""}
    lines = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', "<episodedetails>"]
    lines += [f"  <{k}>{escape(str(v))}</{k}>" for k, v in tags.items() if v]
    if info.get("id"):
        site = escape(str(info.get("extractor_key") or "video").lower())
        lines.append(f'  <uniqueid type="{site}" default="true">{escape(str(info["id"]))}</uniqueid>')
    return "\n".join(lines + ["</episodedetails>"]) + "\n"


def _show_nfo(title: str, info: dict) -> str:
    """Jellyfin/Kodi show details for a task folder (the 'show'), using the channel name from one video."""
    studio = info.get("channel") or info.get("uploader") or ""
    lines = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', "<tvshow>", f"  <title>{escape(title)}</title>"]
    if studio:
        lines.append(f"  <studio>{escape(str(studio))}</studio>")
    return "\n".join(lines + ["</tvshow>"]) + "\n"


# ── 3. VLC playlist files ───────────────────────────────────────────────────────
def _write_vlc_playlists(playlists: list, download_root: str) -> int:
    """Write '<playlist>.m3u8' into each playlist folder, listing its downloaded files in playlist order.
    Returns how many playlist files were written."""
    written = 0
    for pl in playlists:
        folder = os.path.join(download_root, *pl.get("folder", []))
        if not os.path.isdir(folder):
            continue
        by_id = {}
        for f in sorted(os.listdir(folder)):
            if f.lower().endswith(_MEDIA_EXTS) and _video_id(f):
                by_id.setdefault(_video_id(f), f)
        files = [by_id[i] for i in pl.get("ids", []) if i in by_id]
        if not files:
            continue
        # Extended M3U in UTF-8 (.m3u8). Paths are relative, so the folder can be moved or shared.
        body = ["#EXTM3U", f"#PLAYLIST:{pl.get('title', '')}"]
        for f in files:
            body += [f"#EXTINF:-1,{f[:f.rfind('[')].strip()}", f]
        name = _safe_name(pl.get("title", ""), "Playlist") + ".m3u8"
        write_text(os.path.join(folder, name), "\n".join(body) + "\n")
        written += 1
    return written
