# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""The message bell (messages.json) and phone notifications (ntfy / Discord).
"""
import datetime as dt
import json
import os
import secrets
import threading
import urllib.request
from typing import Optional

from .common import CONFIG_ROOT, read_text, write_text


NOTIFY_FILE = os.path.join(CONFIG_ROOT, "notify.json")


# ── Notifications (ntfy / Discord) ────────────────────────────────────────────
_NOTIFY_DEFAULTS = {"ntfy": "", "discord": "", "on_finish": True, "on_fail": True,
                    "on_lowdisk": True, "on_all_done": True}


def _notify_settings() -> dict:
    """Phone notification settings (ntfy / Discord addresses and which events) merged over the defaults."""
    s = dict(_NOTIFY_DEFAULTS)
    try:
        s.update(json.loads(read_text(NOTIFY_FILE) or "{}"))
    except ValueError:
        pass
    return s


def _send_notification(title: str, message: str, tag: str = "information_source",
                       settings: Optional[dict] = None) -> list:
    """Send one notification to ntfy and/or Discord. Returns a list of error texts (empty = sent)."""
    s = settings or _notify_settings()
    errors = []
    if s.get("ntfy"):
        try:
            req = urllib.request.Request(
                s["ntfy"], data=message.encode("utf-8"), method="POST",
                headers={"Title": title.encode("ascii", "ignore").decode(), "Tags": tag})
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as exc:
            errors.append(f"ntfy: {exc}")
    if s.get("discord"):
        try:
            body = json.dumps({"content": f"**{title}**\n{message}"[:1900]}).encode("utf-8")
            req = urllib.request.Request(s["discord"], data=body, method="POST",
                                         headers={"Content-Type": "application/json", "User-Agent": "SimpleSiteRip"})
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as exc:
            errors.append(f"Discord: {exc}")
    return errors


def _notify(event: str, title: str, message: str, slug: str = "") -> None:
    """Record an event in the message bell and, if switched on for it, send a phone notification
    in the background. event: finish | fail | lowdisk | all_done.
    """
    level = {"finish": "ok", "fail": "error", "lowdisk": "warn", "all_done": "ok"}.get(event, "info")
    _add_message(level, title, message, slug)
    s = _notify_settings()
    if not (s.get("ntfy") or s.get("discord")) or not s.get("on_" + event):
        return
    tag = {"finish": "white_check_mark", "fail": "x", "lowdisk": "warning", "all_done": "tada"}.get(event, "bell")
    threading.Thread(target=_send_notification, args=(title, message, tag, s), daemon=True).start()


# ── Messages (bell + warning bar) ────────────────────────────────────────────
_MESSAGES_LOCK = threading.Lock()
_MESSAGES_MAX = 500
_MESSAGES_KEEP_ARCHIVED_DAYS = 30


def _messages_path() -> str:
    """Where the message bell's items are stored."""
    return os.path.join(CONFIG_ROOT, "messages.json")


def _load_messages() -> list:
    """All bell messages, oldest first ([] when the file is missing or damaged)."""
    try:
        return json.loads(read_text(_messages_path()) or "[]")
    except ValueError:
        return []


def _add_message(level: str, title: str, text: str, slug: str = "") -> None:
    """level: ok | info | warn | error. warn/error also show in the warning bar until archived."""
    now = dt.datetime.now()
    cutoff = (now - dt.timedelta(days=_MESSAGES_KEEP_ARCHIVED_DAYS)).isoformat(timespec="seconds")
    with _MESSAGES_LOCK:
        items = [m for m in _load_messages() if not (m.get("archived") and m.get("time", "") < cutoff)]
        items.append({"id": secrets.token_hex(6), "time": now.isoformat(timespec="seconds"), "level": level,
                      "title": title, "text": text, "slug": slug, "archived": False})
        write_text(_messages_path(), json.dumps(items[-_MESSAGES_MAX:], indent=1))
