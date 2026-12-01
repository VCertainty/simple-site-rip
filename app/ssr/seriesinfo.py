# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Series details from AniList (a free, public anime & manga database at anilist.co): summary, genres, status
and chapter count, written into each chapter's ComicInfo.xml so Kavita's series page isn't bare.

Optional (Config > Library > "Look up series details"). Only the series name is sent. Answers are cached in
config/series_details.json: a found series is asked again after 30 days, a series AniList doesn't know after 7.
"""
import datetime as dt
import json
import os
import re
import threading
import urllib.error
import urllib.request

from .common import APP_NAME, CONFIG_ROOT, log, read_text, write_text

ANILIST_URL = "https://graphql.anilist.co"
CACHE_FILE = os.path.join(CONFIG_ROOT, "series_details.json")
_FOUND_DAYS, _MISSING_DAYS = 30, 7
_LOCK = threading.Lock()
# GraphQL (a query language: we name exactly the fields we want back). MANGA also covers manhwa and webtoons.
_QUERY = """query ($s: String) { Media(search: $s, type: MANGA) {
  title { romaji english } description(asHtml: false) genres status chapters siteUrl } }"""


def _series_details(series: str) -> dict:
    """{'title', 'summary', 'genres', 'status', 'chapters', 'url'} for a series name, or {} if not found or
    AniList can't be reached (cached either way, see the module note)."""
    key = series.strip().lower()
    if not key:
        return {}
    with _LOCK:
        cache = _read_cache()
        hit = cache.get(key)
        if hit and _fresh(hit):
            return hit.get("details", {})
        details = _ask_anilist(series)
        if details is None:   # network trouble: don't cache, try again next run
            return hit.get("details", {}) if hit else {}
        cache[key] = {"at": dt.date.today().isoformat(), "details": details}
        write_text(CACHE_FILE, json.dumps(cache, indent=1, ensure_ascii=False))
        return details


def _fresh(entry: dict) -> bool:
    """Whether a cached answer is recent enough to use."""
    days = _FOUND_DAYS if entry.get("details") else _MISSING_DAYS
    try:
        return (dt.date.today() - dt.date.fromisoformat(entry.get("at", ""))).days < days
    except ValueError:
        return False


def _read_cache() -> dict:
    """The cached answers, or {}."""
    try:
        data = json.loads(read_text(CACHE_FILE) or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _ask_anilist(series: str):
    """Ask AniList about one series: the details dict, {} when it doesn't know the series, None on errors."""
    body = json.dumps({"query": _QUERY, "variables": {"s": series}}).encode()
    req = urllib.request.Request(ANILIST_URL, data=body, headers={
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": APP_NAME})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            media = (json.loads(resp.read().decode("utf-8")).get("data") or {}).get("Media")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:   # AniList answers "not found" with 404
            return {}
        log.info("AniList lookup failed for %s: %s", series, exc)
        return None
    except (OSError, ValueError) as exc:
        log.info("AniList lookup failed for %s: %s", series, exc)
        return None
    if not media:
        return {}
    title = media.get("title") or {}
    return {"title": title.get("english") or title.get("romaji") or series,
            "summary": _plain(media.get("description") or ""), "genres": media.get("genres") or [],
            "status": media.get("status") or "", "chapters": media.get("chapters") or 0,
            "url": media.get("siteUrl") or ""}


def _plain(text: str) -> str:
    """AniList descriptions contain a little HTML (<br>, <i>): turn it into plain text."""
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    return re.sub(r"<[^>]+>", "", text).strip()[:4000]
