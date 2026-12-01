# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Reading library: ComicInfo.xml inside each .cbz/.zip, cover thumbnails, Kavita rescans, and
Organise & tag (full tags from the source site, artist sub-folders, optional age rating).
"""
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.request
import zipfile

from .common import APP_NAME, CONFIG_FILE, CONFIG_ROOT, TASKS_ROOT, _expand_root, log, read_text, write_text
from .messages import _add_message
from .logparse import _long_path, _parse_run, _run_galleries
from .seriesinfo import _series_details


# ── Reading library: ComicInfo.xml in each CBZ + rescan (Kavita) ────────────
LIBRARY_FILE = os.path.join(CONFIG_ROOT, "library.json")
# series_names: give chapters of a series their series name ("c001.cbz" -> "Series Name c001.cbz").
# series_lookup: fill in summary/genres/status from AniList (seriesinfo.py); off by default (asks a website).
_LIBRARY_DEFAULTS = {"comicinfo": True, "series_names": True, "series_lookup": False, "kavita_url": "", "kavita_key": ""}
# ComicInfo's "Manga" field: Kavita and other readers open YesAndRightToLeft series right to left.
_MANGA_FIELD = {"ltr": "No", "rtl": "YesAndRightToLeft"}
_LANG_CODES = {"english": "en", "japanese": "ja", "chinese": "zh", "korean": "ko", "spanish": "es", "french": "fr",
               "german": "de", "russian": "ru", "portuguese": "pt", "italian": "it", "thai": "th", "vietnamese": "vi"}


def _library_settings() -> dict:
    """Reading-library settings from config/library.json merged over the defaults
    (ComicInfo on/off, Kavita address and key, comics folder, organise options).
    """
    s = dict(_LIBRARY_DEFAULTS)
    try:
        s.update(json.loads(read_text(LIBRARY_FILE) or "{}"))
    except ValueError:
        pass
    return s


def _as_list(v) -> list:
    """Always a list of strings: None/'' -> [], a single value -> [value], a list -> its items."""
    if not v:
        return []
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]


def _comicinfo_xml(meta: dict, url: str = "", pages: int = 0, direction: str = "", details: dict = None) -> str:
    """Build ComicInfo.xml (read by Kavita, Komga and most comic readers) from gallery-dl's gallery metadata.
    direction: the task's reading direction ('ltr' / 'rtl' / ''). details: series details from AniList, if any."""
    details = details or {}
    from xml.sax.saxutils import escape
    title = str(meta.get("title") or meta.get("title_en") or meta.get("gallery_title") or meta.get("name") or "").strip()
    lang = str(meta.get("lang") or "").strip() or _LANG_CODES.get(str(meta.get("language") or "").lower(), "")
    # A chapter of a series (manga sites) has "manga" and "chapter"; a single gallery only has a title.
    series = str(meta.get("manga") or "").strip()
    number = f"{meta['chapter']}{meta.get('chapter_minor') or ''}" if series and meta.get("chapter") not in (None, "") else ""
    fields = [
        ("Series", series or (_meta_from_filename(title)["title"] if title else "")), ("Number", number),
        ("Title", title),
        ("LocalizedSeries", str(meta.get("title_ja") or "").strip()),
        ("Writer", ", ".join(_as_list(meta.get("artist") or meta.get("author") or meta.get("artists")))),
        ("Penciller", ", ".join(_as_list(meta.get("artist") or meta.get("artists")))),
        ("Teams", ", ".join(_as_list(meta.get("group") or meta.get("groups")))),
        ("Characters", ", ".join(_as_list(meta.get("characters")))),
        ("Summary", details.get("summary", "")),
        ("Genre", ", ".join(_as_list(meta.get("parody") or meta.get("parodies"))) or ", ".join(details.get("genres", []))),
        # Count = how many chapters the series has in total; only known (and final) once it has finished
        ("Count", str(details["chapters"]) if details.get("status") == "FINISHED" and details.get("chapters") else ""),
        ("Manga", _MANGA_FIELD.get(direction, "")),
        ("Tags", ", ".join(_as_list(meta.get("tags")))),
        ("LanguageISO", lang),
        ("PageCount", str(meta.get("count") or pages or "")),
        ("Web", ",".join(u for u in (url, details.get("url", "")) if u)),   # Kavita shows each as a link
    ]
    body = "".join(f"  <{k}>{escape(v)}</{k}>\n" for k, v in fields if v)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n' + body + "</ComicInfo>\n")


def _put_comicinfo(archive: str, xml: str) -> bool:
    """Add ComicInfo.xml to a .cbz/.zip unless it already has one."""
    with zipfile.ZipFile(_long_path(archive), "a") as z:
        if any(n.lower() == "comicinfo.xml" for n in z.namelist()):
            return False
        z.writestr("ComicInfo.xml", xml)
    return True


THUMBS_DIR = os.path.join(os.path.dirname(TASKS_ROOT.rstrip("/\\")), "cache", "thumbs")
THUMBS_KEEP_DAYS = 7
_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")


def _thumb_key(archive_name: str) -> str:
    """File name (without extension) of the saved cover for an archive: a short hash of its name."""
    return hashlib.sha1(os.path.basename(archive_name).encode("utf-8")).hexdigest()[:20]


def _save_thumb(archive: str) -> None:
    """Keep the first page of a new archive as its cover for the Today page (kept 7 days)."""
    try:
        with zipfile.ZipFile(_long_path(archive)) as z:
            pages = sorted(n for n in z.namelist() if n.lower().endswith(_IMG_EXT))
            if not pages:
                return
            os.makedirs(THUMBS_DIR, exist_ok=True)
            ext = os.path.splitext(pages[0])[1].lower()
            with open(os.path.join(THUMBS_DIR, _thumb_key(archive) + ext), "wb") as f:
                f.write(z.read(pages[0]))
    except (OSError, zipfile.BadZipFile):
        pass


_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')   # characters Windows doesn't allow in file names


def _series_file_name(pack_name: str, meta: dict) -> str:
    """New name for a chapter of a series: 'c001.cbz' -> 'Series Name c001.cbz'.

    Uses the "manga" (series) field gallery-dl gives chapters on manga sites. Returns '' when there is nothing
    to do: a single gallery (no series or chapter), or a name that already starts with the series.
    """
    series = _BAD_NAME_CHARS.sub("", str(meta.get("manga") or "")).strip(" .")   # Windows-safe file name
    if not series or meta.get("chapter") in (None, "") or pack_name.lower().startswith(series.lower()):
        return ""
    return f"{series} {pack_name}"


def _rename_chapter(archive: str, meta: dict) -> str:
    """Give a chapter's archive its series name ('c001.cbz' -> 'Series c001.cbz'). Returns the new path, or ''
    when there is nothing to do, the new name is already taken (never overwrites) or the rename fails."""
    new_name = _series_file_name(os.path.basename(archive), meta)
    if not new_name:
        return ""
    new = os.path.join(os.path.dirname(archive), new_name)
    try:
        if not os.path.exists(_long_path(new)):
            os.rename(_long_path(archive), _long_path(new))
            return new
    except OSError:
        log.warning("Could not rename %s to %s", archive, new_name, exc_info=True)
    return ""


def _add_comicinfo(task_folder: str, direction: str = "") -> dict:
    """After a run: put ComicInfo.xml into each packed gallery, give chapters their series name (if that setting
    is on), then remove the info.json gallery-dl left behind.

    Returns {old path: new path} for every renamed file, so the "move to" step can still find them.
    """
    renamed = {}
    run = _parse_run(task_folder)
    if not run:
        return renamed
    settings = _library_settings()
    for it in _run_galleries(run):   # one entry per chapter folder for a series link
        folder = it.get("folder")
        if not folder:
            continue
        info = os.path.join(folder, "info.json")
        if not os.path.exists(_long_path(info)):
            continue
        pack = it.get("pack") or {}
        archive = os.path.join(os.path.dirname(folder), pack["name"]) if pack.get("exists") else ""
        done = bool(archive) and it.get("status") == "done"
        meta = {}
        if done:
            _save_thumb(archive)   # before any rename: the Today page finds covers by the original name
            try:
                meta = json.loads(read_text(_long_path(info)) or "{}")
            except ValueError:
                log.warning("Unreadable info.json in %s", folder)
        if done and settings.get("comicinfo"):
            series = str(meta.get("manga") or "").strip()
            details = _series_details(series) if series and settings.get("series_lookup") else {}
            try:
                _put_comicinfo(archive, _comicinfo_xml(meta, it.get("url") or "", it.get("files") or 0, direction, details))
            except (OSError, zipfile.BadZipFile):
                log.warning("Could not add ComicInfo.xml to %s", archive, exc_info=True)
        new = _rename_chapter(archive, meta) if done and settings.get("series_names") else ""
        if new:
            renamed[archive] = new
        if archive or it.get("status") in ("skipped", "empty"):
            try:   # the folder only held info.json (files are in the archive, or were skipped)
                os.remove(_long_path(info))
                if not os.listdir(_long_path(folder)):
                    os.rmdir(_long_path(folder))
            except OSError:
                pass
    return renamed


_NAME_LANG_RE = re.compile(r"\[(" + "|".join(_LANG_CODES) + r")\]", re.I)


def _meta_from_filename(stem: str) -> dict:
    """Best-effort details from a name like '123 (Event) [Artist] Title (Series) [English] {Group}'."""
    meta = {}
    m = _NAME_LANG_RE.search(stem)
    if m:
        meta["language"] = m.group(1)
    artist = re.search(r"\[([^\]]+)\]", stem)
    if artist and artist.group(1).lower() not in _LANG_CODES:
        meta["artist"] = [artist.group(1).strip()]
    title = re.sub(r"^\d+\s+", "", stem)
    title = re.sub(r"\[[^\]]*\]|\{[^}]*\}|^\([^)]*\)\s*", " ", title)
    meta["title"] = re.sub(r"\s+", " ", title).strip(" -_") or stem
    return meta


def _backfill_comicinfo(folder: str) -> None:
    """Add ComicInfo.xml (from the file name) to every .cbz/.zip in a folder that has none. Runs in the background."""
    added = had = bad = 0
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith((".cbz", ".zip")):
            continue
        path = os.path.join(folder, name)
        try:
            with zipfile.ZipFile(_long_path(path)) as z:
                pages = sum(1 for n in z.namelist() if n.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")))
            if _put_comicinfo(path, _comicinfo_xml(_meta_from_filename(os.path.splitext(name)[0]), "", pages)):
                added += 1
            else:
                had += 1
        except (OSError, zipfile.BadZipFile):
            bad += 1
    _add_message("warn" if bad else "ok", "ComicInfo added to existing files",
                 f"{folder}: added to {added}, {had} already had one" + (f", {bad} could not be opened." if bad else "."))
    _library_rescan()


def _library_rescan() -> str:
    """Ask Kavita to rescan its libraries. Returns '' on success, else the problem."""
    s = _library_settings()
    url, key = s.get("kavita_url", "").rstrip("/"), s.get("kavita_key", "")
    if not (url and key):
        return "No Kavita address / API key set."
    try:
        req = urllib.request.Request(url + "/api/Library/scan-all", method="POST", data=b"",
                                     headers={"x-api-key": key, "User-Agent": APP_NAME})
        with urllib.request.urlopen(req, timeout=15) as r:
            return "" if r.status < 300 else f"Kavita answered {r.status}."
    except Exception as exc:
        log.warning("Kavita rescan failed: %s", exc)
        return str(exc)


# ── Organise & tag the comics folder: full tags from the source site, artist sub-folders ──
ORGANISE_STATE = os.path.join(CONFIG_ROOT, "organise_state.json")
ORGANISE_MARK = "Tagged by Simple Site Rip"
ORGANISE_RETRY_DAYS = 30            # a gallery the site no longer has is retried after this long
ORGANISE_GAP_S = 2.0                # pause between site lookups (some sites rate-limit hard)
_ORG_LOCK = threading.Lock()
_ORG_JOB = {"running": False, "step": "", "done": 0, "total": 0, "tagged": 0, "moved": 0, "failed": 0, "last": ""}


def _comicinfo_read(archive: str) -> dict:
    """The fields of a .cbz's ComicInfo.xml (empty when it has none)."""
    import xml.etree.ElementTree as ET
    try:
        with zipfile.ZipFile(_long_path(archive)) as z:
            name = next((n for n in z.namelist() if n.lower() == "comicinfo.xml"), "")
            if not name:
                return {}
            root = ET.fromstring(z.read(name))
        return {el.tag: (el.text or "").strip() for el in root}
    except (OSError, zipfile.BadZipFile, ET.ParseError):
        return {}


def _comicinfo_replace(archive: str, xml: str) -> None:
    """Put a new ComicInfo.xml into a .cbz. When the old one is the last entry (how this app adds it), only the
    end of the file is rewritten; otherwise the archive is rebuilt next to itself and swapped in."""
    path = _long_path(archive)
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
    old = [i for i in infos if i.filename.lower() == "comicinfo.xml"]
    last = max(infos, key=lambda i: i.header_offset) if infos else None
    if len(old) == 1 and last is not None and old[0].header_offset == last.header_offset:
        with zipfile.ZipFile(path, "a") as z:   # drop the last entry, then append the new one in its place
            info = next(i for i in z.filelist if i.header_offset == last.header_offset)
            z.filelist.remove(info)
            del z.NameToInfo[info.filename]
            z.start_dir = info.header_offset
            z.fp.seek(z.start_dir)
            z._didModify = True
            z.writestr("ComicInfo.xml", xml)
        return
    tmp = path + ".ssr-tmp"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w") as dst:
        for i in src.infolist():
            if i.filename.lower() != "comicinfo.xml":
                dst.writestr(i, src.read(i), compress_type=i.compress_type)
        dst.writestr("ComicInfo.xml", xml)
    os.replace(tmp, path)


def _proper_case(name: str, stem: str) -> str:
    """'ohkami ryosuke' -> 'Ohkami Ryosuke': the spelling used in the file name, else title case."""
    i = stem.lower().find(name.lower())
    return stem[i:i + len(name)] if i >= 0 and name else name.title()


def _gallery_lookup(url: str) -> dict:
    """Gallery metadata from the site through gallery-dl (metadata only - nothing is downloaded)."""
    from gallery_dl import config as gconfig, extractor
    from gallery_dl.extractor.message import Message
    if not getattr(_gallery_lookup, "_loaded", False):
        gconfig.load([CONFIG_FILE])
        _gallery_lookup._loaded = True
    ex = extractor.find(url)
    if not ex:
        raise LookupError("no extractor for this site")
    for msg in ex:
        if msg[0] == Message.Directory:
            return dict(msg[-1])
    raise LookupError("the site returned no gallery")


def _source_url(archive: str, info: dict) -> str:
    """The gallery's page: ComicInfo's Web link, else built from the file name's leading ID and the site prefix of
    the page names ('site_123_001.jpg') with library.json "organise_sources": {"site": "https://…/{id}/"}."""
    if info.get("Web", "").startswith("http"):
        return info["Web"]
    m = re.match(r"(\d{1,10})\s", os.path.basename(archive))
    sources = _library_settings().get("organise_sources") or {}
    if not (m and sources):
        return ""
    try:
        with zipfile.ZipFile(_long_path(archive)) as z:
            first = next((n for n in z.namelist() if not n.lower().endswith(".xml")), "")
    except (OSError, zipfile.BadZipFile):
        return ""
    site = re.match(r"([A-Za-z0-9.-]+)_\d", os.path.basename(first))
    template = sources.get(site.group(1).lower(), "") if site else ""
    return template.replace("{id}", m.group(1)) if "{id}" in template else ""


def _organise_source(url: str) -> str:
    """The library.json "organise_sources" key whose site this URL is on ('' when it is not a gallery site)."""
    host = urllib.parse.urlsplit(url).netloc.lower()
    for key, template in (_library_settings().get("organise_sources") or {}).items():
        if host and urllib.parse.urlsplit(str(template)).netloc.lower() == host:
            return key
    return ""


def _comicinfo_from_fields(info: dict) -> str:
    """Write ComicInfo.xml from a dict of field -> text (empty fields are left out)."""
    from xml.sax.saxutils import escape
    body = "".join(f"  <{k}>{escape(v)}</{k}>\n" for k, v in info.items() if v)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n' + body + "</ComicInfo>\n")


def _artist_folder(info: dict) -> str:
    """Sub-folder name for a file in Organise & tag: its first writer (or group), made safe for Windows."""
    name = (info.get("Writer") or info.get("Teams") or "").split(",")[0].strip() or "_No artist"
    name = _BAD_NAME_CHARS.sub("_", name).strip(" .") or "_No artist"
    return name[:80]


def _organise_settings() -> dict:
    """Whether Organise & tag runs by itself, and whether it sorts files into artist folders."""
    s = _library_settings()
    return {"auto": s.get("organise_auto", True), "by_artist": s.get("organise_by_artist", True)}


def _organise_library(full: bool = False, reason: str = "") -> None:
    """Tag and sort the comics folder. Quick mode only looks at loose files in the top folder (new arrivals);
    full mode checks every file in every sub-folder."""
    root = _expand_root(_library_settings().get("comics_folder", ""))
    if not root or not os.path.isdir(root) or not _ORG_LOCK.acquire(blocking=False):
        return
    job = _ORG_JOB
    try:
        files = []
        if full:
            for dirpath, _dirs, names in os.walk(root):
                files += [os.path.join(dirpath, n) for n in names if n.lower().endswith((".cbz", ".zip"))]
        else:
            files = [os.path.join(root, n) for n in os.listdir(root) if n.lower().endswith((".cbz", ".zip"))
                     and os.path.isfile(os.path.join(root, n))]
        if not files:
            return
        files.sort()
        job.update(running=True, step="Starting…", done=0, total=len(files), tagged=0, moved=0, failed=0)
        try:
            state = json.loads(read_text(ORGANISE_STATE) or "{}")
        except ValueError:
            state = {}
        failed_at = state.setdefault("failed", {})
        by_artist = _organise_settings()["by_artist"]
        problems, last_lookup = [], 0.0
        for path in files:
            name = os.path.basename(path)
            job.update(step=name, done=job["done"] + 1)
            info = _comicinfo_read(path)
            url = _source_url(path, info)
            source = _organise_source(url) if url else ""
            if url and not source:   # e.g. a chapter of a series from another site: leave it where it is
                continue
            rating = str((_library_settings().get("organise_age_rating") or {}).get(source) or "")
            recent_fail = url and time.time() - failed_at.get(url, 0) < ORGANISE_RETRY_DAYS * 86400
            if ORGANISE_MARK not in info.get("Notes", "") and url and not recent_fail:
                time.sleep(max(0.0, ORGANISE_GAP_S - (time.time() - last_lookup)))
                last_lookup = time.time()
                try:
                    meta = _gallery_lookup(url)
                    stem = os.path.splitext(name)[0]
                    for key in ("artist", "group", "parody", "characters"):
                        meta[key] = [_proper_case(v, stem) for v in _as_list(meta.get(key))
                                     if v.lower() not in ("original", "various")]
                    raw = str(meta.get("title_en") or meta.get("title") or stem)
                    meta["title"] = _meta_from_filename(raw)["title"]
                    if meta.get("title_ja"):
                        meta["title_ja"] = _meta_from_filename(str(meta["title_ja"]))["title"]
                    pages = int(info.get("PageCount") or 0)
                    extra = f"  <AgeRating>{rating}</AgeRating>\n" if rating else ""
                    xml = _comicinfo_xml(meta, url, pages).replace(
                        "</ComicInfo>", f"{extra}  <Notes>{ORGANISE_MARK}</Notes>\n</ComicInfo>")
                    _comicinfo_replace(path, xml)
                    failed_at.pop(url, None)
                    job["tagged"] += 1
                    info = _comicinfo_read(path)
                except Exception as exc:   # gone from the site, rate limit, file in use…
                    if isinstance(exc, LookupError) or type(exc).__name__ == "NotFoundError":
                        failed_at[url] = time.time()   # only "the site doesn't have it" waits 30 days
                    job["failed"] += 1
                    problems.append(f"{name}: {str(exc)[:120]}")
                    log.warning("Organise: lookup/tag failed for %s: %s", name, exc)
            elif rating and info and info.get("AgeRating") != rating:   # tagged before age ratings existed
                try:
                    info["AgeRating"] = rating
                    info["Notes"] = info.pop("Notes", "")   # keep Notes last
                    _comicinfo_replace(path, _comicinfo_from_fields(info))
                    job["tagged"] += 1
                except (OSError, zipfile.BadZipFile) as exc:
                    problems.append(f"{name}: age rating not added ({exc})")
            if not info:   # no ComicInfo at all: build one from the file name so it can still be sorted
                try:
                    _put_comicinfo(path, _comicinfo_xml(_meta_from_filename(os.path.splitext(name)[0])))
                    info = _comicinfo_read(path)
                except (OSError, zipfile.BadZipFile):
                    pass
            if by_artist and info:
                dest_dir = os.path.join(root, _artist_folder(info))
                if os.path.normcase(os.path.dirname(path)) != os.path.normcase(dest_dir):
                    dest = os.path.join(dest_dir, name)
                    try:
                        if os.path.exists(_long_path(dest)):
                            raise OSError("a file with this name is already there")
                        os.makedirs(_long_path(dest_dir), exist_ok=True)
                        shutil.move(_long_path(path), _long_path(dest))
                        job["moved"] += 1
                    except OSError as exc:
                        problems.append(f"{name}: not moved ({exc})")
        if full:   # tidy up artist folders left empty
            for dirpath, dirs, names in os.walk(root, topdown=False):
                if dirpath != root and not dirs and not names:
                    try:
                        os.rmdir(dirpath)
                    except OSError:
                        pass
        state["last_full" if full else "last_quick"] = time.time()
        write_text(ORGANISE_STATE, json.dumps(state, indent=1))
        summary = (f"Checked {job['total']} file(s): tagged {job['tagged']}, moved {job['moved']} into artist folders"
                   + (f", {job['failed']} lookup(s) failed (retried in {ORGANISE_RETRY_DAYS} days)" if job["failed"] else "")
                   + ".")
        job["last"] = time.strftime("%d %b %H:%M") + " - " + summary
        if job["tagged"] or job["moved"] or problems or full:
            _add_message("warn" if problems else "ok", f"Library organised{' (' + reason + ')' if reason else ''}",
                         summary + (" Problems: " + "; ".join(problems[:8]) if problems else ""))
        if job["tagged"] or job["moved"] or full:
            _library_rescan()
    except Exception:
        log.warning("Organise run failed", exc_info=True)
        job["last"] = time.strftime("%d %b %H:%M") + " - stopped by an error (see the log)."
    finally:
        job.update(running=False, step="")
        _ORG_LOCK.release()


def _organise_auto_quick() -> None:
    """Every 10 minutes: tag and sort new loose files in the comics folder (if auto is on)."""
    if _organise_settings()["auto"]:
        _organise_library(full=False, reason="new files")


def _organise_auto_full() -> None:
    """Sundays 4 am: check every file in the comics folder (if auto is on)."""
    if _organise_settings()["auto"]:
        _organise_library(full=True, reason="weekly check")
