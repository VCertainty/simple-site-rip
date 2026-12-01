# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
"""Reading tasks: helpers for series (manga, webtoons, comics with chapters).

- Replace a site's domain in every task (sites move address often).
- Which chapters a run brought in, per series (for "new chapter" alerts).
- Series that have had no new chapter for months are skipped on scheduled runs (a run started by hand checks all).
- Missing chapters: gaps in a series' chapter numbers, and a run that fetches just those again.
- Per-task reading options (reading.json): reading direction (written into ComicInfo for Kavita) and
  preferred translation groups (one version per chapter on sites where several groups post the same chapter).
"""
import datetime as dt
import json
import os
import re
from urllib.parse import urlsplit, urlunsplit

from .common import CONFIG_ROOT, TASKS_ROOT, _expand_root, is_valid_slug, read_text, write_text
from .logparse import _run_galleries, _task_destination

READING_FILE = "reading.json"          # in a task folder: reading direction and preferred groups
READING_DEFAULTS = {"direction": "", "groups": ""}
DIRECTIONS = ("", "ltr", "rtl")        # not set, left to right (comics), right to left (manga)
ACTIVITY_FILE = "series_activity.json"  # in a task folder: {series link: date it last brought a new chapter}
SERIES_FILE = "series_links.json"      # in a task folder: {series folder name: the link it comes from}
REFETCH_FILE = "refetch_urls.txt"      # in a task folder: the URL list for "fetch missing chapters"
STALE_RUN_INPUT = "run_urls.txt"       # in a task folder: urls.txt without quiet series (scheduled runs)
QUIET_FILE = os.path.join(CONFIG_ROOT, "series_quiet_months.txt")
QUIET_DEFAULT = 6
_CHAPTER_RE = re.compile(r"(?:^|[\s_])c(\d{1,5})(?:\.(\d+))?$", re.I)   # "Series c045" or "c045" or "c045.5"


# ── Per-task reading options ────────────────────────────────────────────────────
def _reading_options(task_folder: str) -> dict:
    """A reading task's options from reading.json, limited to allowed values."""
    opts = dict(READING_DEFAULTS)
    try:
        opts.update(json.loads(read_text(os.path.join(task_folder, READING_FILE)) or "{}"))
    except ValueError:
        pass
    if opts.get("direction") not in DIRECTIONS:
        opts["direction"] = ""
    opts["groups"] = _clean_groups(opts.get("groups"))
    return opts


def _clean_reading_options(form) -> dict:
    """Reading options from the task form (fields reading_direction, reading_groups), limited to allowed values."""
    direction = form.get("reading_direction", "")
    return {"direction": direction if direction in DIRECTIONS else "",
            "groups": _clean_groups(form.get("reading_groups", ""))}


def _clean_groups(text) -> str:
    """Preferred groups as 'Group A, Group B' (commas separate names; quotes and backslashes removed)."""
    names = [re.sub(r"[\"'\\]", "", g).strip() for g in str(text or "").split(",")]
    return ", ".join(n for n in names if n)[:300]


def _groups_filter_args(opts: dict) -> list:
    """gallery-dl options that only download chapters posted by one of the preferred groups, or [].
    'group' is the translation group gallery-dl gives a chapter on multi-group sites; chapters without one
    (single-group sites) are always kept."""
    expr = _groups_expr(opts)
    return ["--chapter-filter", expr] if expr else []


def _groups_expr(opts: dict) -> str:
    """The chapter-filter expression (Python, evaluated by gallery-dl) for the preferred groups, or ''."""
    names = [g.strip().lower() for g in opts.get("groups", "").split(",") if g.strip()]
    if not names:
        return ""
    groups = "locals().get('group')"   # a name or a list of names, depending on the site
    return (f"not {groups} or any(str(g).lower() in {names!r} for g in "
            f"({groups} if isinstance({groups}, list) else [{groups}]))")


# ── Replace a site's domain ─────────────────────────────────────────────────────
def _host(text: str) -> str:
    """'https://www.Example.com/x' or 'example.com' -> 'example.com'."""
    text = (text or "").strip().lower()
    host = urlsplit(text if "//" in text else "//" + text).hostname or ""
    return host[4:] if host.startswith("www.") else host


def _replace_domain(old: str, new: str, force: bool = False) -> dict:
    """Swap the domain old for new in every task's links. Before changing anything, checks that gallery-dl
    recognises links on the new domain (an unrecognised one would stop every task); force skips that check.
    Returns {'tasks': [names changed], 'links': n, 'problem': text or ''}."""
    old_h, new_h = _host(old), _host(new)
    if not old_h or not new_h or "." not in new_h or old_h == new_h:
        return {"tasks": [], "links": 0, "problem": "Enter the old and the new domain, e.g. oldsite.com and newsite.net."}
    plan = {}
    for slug in sorted(os.listdir(TASKS_ROOT)):
        path = os.path.join(TASKS_ROOT, slug, "urls.txt")
        if not is_valid_slug(slug) or not os.path.exists(path):
            continue
        lines, n = [], 0
        for line in read_text(path).splitlines():
            parts = urlsplit(line.strip())
            if parts.scheme in ("http", "https") and _host(parts.netloc) == old_h:
                line, n = urlunsplit(parts._replace(netloc=new_h)), n + 1
            lines.append(line)
        if n:
            plan[slug] = (lines, n)
    if not plan:
        return {"tasks": [], "links": 0, "problem": f"No task has links on {old_h}."}
    sample = next(l for lines, _ in plan.values() for l in lines if _host(urlsplit(l).netloc) == new_h)
    if not force:
        from gallery_dl import extractor
        try:
            known = extractor.find(sample) is not None
        except Exception:   # some extractors raise while matching odd links
            known = False
        if not known:
            return {"tasks": [], "links": 0, "problem": f"gallery-dl doesn't recognise links on {new_h} yet. Update it "
                    "(Config > Tool versions) and try again, or tick 'change anyway'."}
    names = []
    for slug, (lines, n) in plan.items():
        write_text(os.path.join(TASKS_ROOT, slug, "urls.txt"), "\n".join(lines) + "\n")
        names.append(read_text(os.path.join(TASKS_ROOT, slug, "name.txt")).strip() or slug)
    return {"tasks": names, "links": sum(n for _, n in plan.values()), "problem": ""}


# ── What a run brought in ───────────────────────────────────────────────────────
def _new_chapters(run: dict) -> dict:
    """{series: ['c088', 'c089']} for the chapters this run downloaded (skipped ones don't count)."""
    out = {}
    for g in _run_galleries(run or {}):
        if g.get("status") != "done" or not g.get("files") or not g.get("folder"):
            continue
        chapter = os.path.basename(g["folder"])
        series = os.path.basename(os.path.dirname(g["folder"]))
        if _CHAPTER_RE.search(chapter):
            out.setdefault(series, []).append(chapter)
    return out


def _new_chapters_text(new: dict, limit: int = 6) -> str:
    """'Damn Reincarnation: c088, c089. Dungeon Odyssey: c180.' (long lists shortened)."""
    parts = []
    for series, chapters in sorted(new.items()):
        chapters = sorted(chapters, key=_chapter_key)
        shown = ", ".join(chapters[:limit]) + (f" and {len(chapters) - limit} more" if len(chapters) > limit else "")
        parts.append(f"{series}: {shown}.")
    return " ".join(parts)


def _chapter_key(name: str) -> tuple:
    """Sort key for 'c045' / 'Series c045.5': (45, 5)."""
    m = _CHAPTER_RE.search(os.path.splitext(name)[0])
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (10 ** 9, 0)


# ── Series that went quiet ──────────────────────────────────────────────────────
def _record_series(task_folder: str, run: dict) -> None:
    """After a run: note today for each series link that brought something new (or is new to the task), and
    remember which link each series folder comes from (for 'fetch missing chapters')."""
    today = dt.date.today().isoformat()
    activity = _read_json(os.path.join(task_folder, ACTIVITY_FILE))
    links = _read_json(os.path.join(task_folder, SERIES_FILE))
    for it in (run or {}).get("items", []):
        url = it.get("url")
        if not url:
            continue
        if it.get("files") or url not in activity:
            activity[url] = today
        for d in it.get("_dirs") or []:
            links[os.path.basename(os.path.dirname(d))] = url
    write_text(os.path.join(task_folder, ACTIVITY_FILE), json.dumps(activity, indent=1))
    write_text(os.path.join(task_folder, SERIES_FILE), json.dumps(links, indent=1, ensure_ascii=False))


def _quiet_links(task_folder: str, months: int) -> list:
    """Series links with no new chapter for at least `months` months (0 = never skip)."""
    if not months:
        return []
    cutoff = (dt.date.today() - dt.timedelta(days=int(months) * 30)).isoformat()
    return [url for url, day in _read_json(os.path.join(task_folder, ACTIVITY_FILE)).items() if day < cutoff]


def _reading_run_input(task_folder: str, urls_file: str, months: int) -> tuple:
    """For a scheduled run: the URL list without quiet series. Returns (file to read, how many were skipped);
    the file is urls_file itself when nothing is skipped."""
    quiet = set(_quiet_links(task_folder, months))
    lines = read_text(os.path.join(task_folder, urls_file)).splitlines()
    kept = [l for l in lines if l.strip() not in quiet]
    if len(kept) == len(lines):
        return urls_file, 0
    write_text(os.path.join(task_folder, STALE_RUN_INPUT), "\n".join(kept) + "\n")
    return STALE_RUN_INPUT, len(lines) - len(kept)


def _series_quiet_months() -> int:
    """After how many months without a new chapter a series is skipped on scheduled runs (0 = never)."""
    try:
        return max(0, min(60, int(read_text(QUIET_FILE).strip() or QUIET_DEFAULT)))
    except ValueError:
        return QUIET_DEFAULT


def _set_series_quiet_months(n) -> None:
    """Save the quiet-series months setting (0-60)."""
    write_text(QUIET_FILE, str(max(0, min(60, int(n)))))


# ── Missing chapters ────────────────────────────────────────────────────────────
def _series_folders(task_folder: str) -> dict:
    """{series name: [folders holding its chapters]}: in the task's download folder and its 'move to' folder."""
    links = _read_json(os.path.join(task_folder, SERIES_FILE))
    roots = [_task_destination(read_text(os.path.join(task_folder, "command.txt")) or "")]
    move_to = read_text(os.path.join(task_folder, "move_to.txt")).strip()
    if move_to:
        roots.append(_expand_root(move_to))
    out = {}
    for series in links:
        for root in roots:
            if not os.path.isdir(root):
                continue
            for site in os.listdir(root):   # <root>/<site folder>/<series>
                folder = os.path.join(root, site, series)
                if os.path.isdir(folder):
                    out.setdefault(series, []).append(folder)
    return out


def _chapter_numbers(folders: list) -> set:
    """Whole chapter numbers found in file and folder names ('Series c045.cbz', 'c045', 'c045.5' -> 45)."""
    found = set()
    for folder in folders:
        for name in os.listdir(folder):
            m = _CHAPTER_RE.search(os.path.splitext(name)[0] if name.lower().endswith((".cbz", ".zip")) else name)
            if m:
                found.add(int(m.group(1)))
    return found


def _missing_chapters(task_folder: str) -> list:
    """[{'series', 'missing': [45, 46], 'have': n, 'url'}] for series with gaps between their first and last
    chapter. (Some sites skip numbers on purpose, so a gap is a hint, not proof.)"""
    links = _read_json(os.path.join(task_folder, SERIES_FILE))
    out = []
    for series, folders in sorted(_series_folders(task_folder).items()):
        have = _chapter_numbers(folders)
        if len(have) < 2:
            continue
        missing = sorted(set(range(min(have), max(have) + 1)) - have)
        if missing:
            out.append({"series": series, "missing": missing, "have": len(have), "url": links.get(series, "")})
    return out


def _write_refetch_input(task_folder: str, series: str, numbers: list) -> str:
    """Write the URL list for fetching a series' missing chapters again. Returns its file name, or '' when the
    series' link is unknown. The per-link options (gallery-dl input-file syntax: a '-key=value' line applies to
    the next link only) pick just those chapters and turn the download history off, so chapters deleted on
    disk come down again."""
    url = _read_json(os.path.join(task_folder, SERIES_FILE)).get(series, "")
    nums = sorted({int(n) for n in numbers})[:500]
    if not url or not nums:
        return ""
    chapters = "(" + ", ".join(str(n) for n in nums) + ",)"   # a Python tuple, also for one chapter
    expr = f"chapter in {chapters}"
    groups = _groups_expr(_reading_options(task_folder))   # this line replaces the task's own group filter
    if groups:
        expr += f" and ({groups})"
    lines = ["-extractor.chapter-filter=" + json.dumps(expr), "-extractor.archive=null", url]
    write_text(os.path.join(task_folder, REFETCH_FILE), "\n".join(lines) + "\n")
    return REFETCH_FILE


def _read_json(path: str) -> dict:
    """A small JSON object file, or {} when missing or unreadable."""
    try:
        data = json.loads(read_text(path) or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}
