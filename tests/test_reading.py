"""Reading-task helpers: preferred groups, replace domain, new-chapter alerts, quiet series, missing chapters,
reading direction and AniList details in ComicInfo, and the 'site unreachable' hint."""
import datetime as dt
import json
import os

from ssr import library as lib, logparse, readingtools as rt, seriesinfo


def _eval_filter(expr, **chapter):
    """Evaluate a chapter-filter expression the way gallery-dl does (chapter metadata as local names)."""
    return eval(expr, {}, chapter)


def test_preferred_groups_keep_only_their_chapters():
    args = rt._groups_filter_args({"groups": "Team A, team b"})
    assert args[0] == "--chapter-filter"
    assert _eval_filter(args[1], group="Team A")
    assert _eval_filter(args[1], group=["Other", "TEAM B"])        # some sites give a list of groups
    assert not _eval_filter(args[1], group="Other")
    assert _eval_filter(args[1])                                   # no group named: always kept
    assert rt._groups_filter_args({"groups": ""}) == []


def test_reading_options_are_cleaned():
    opts = rt._clean_reading_options({"reading_direction": "sideways", "reading_groups": ' A"x , ,B\\ '})
    assert opts == {"direction": "", "groups": "Ax, B"}
    assert rt._clean_reading_options({"reading_direction": "rtl"})["direction"] == "rtl"


def _make_task(root, slug, urls):
    """A minimal task folder with a name and a URL list."""
    tf = os.path.join(root, slug)
    os.makedirs(tf, exist_ok=True)
    with open(os.path.join(tf, "name.txt"), "w") as f:
        f.write(slug.title())
    with open(os.path.join(tf, "urls.txt"), "w") as f:
        f.write("\n".join(urls) + "\n")
    return tf


def test_replace_domain_in_every_task(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "TASKS_ROOT", str(tmp_path))
    _make_task(str(tmp_path), "one", ["https://www.old.com/series/1", "https://other.com/x"])
    _make_task(str(tmp_path), "two", ["https://old.com/series/2"])
    _make_task(str(tmp_path), "three", ["https://other.com/y"])
    from gallery_dl import extractor
    monkeypatch.setattr(extractor, "find", lambda url: None)        # gallery-dl doesn't know the new domain
    got = rt._replace_domain("old.com", "https://new.net/")
    assert got["links"] == 0 and "doesn't recognise" in got["problem"]
    got = rt._replace_domain("old.com", "new.net", force=True)
    assert got["links"] == 2 and sorted(got["tasks"]) == ["One", "Two"]
    assert (tmp_path / "one" / "urls.txt").read_text().splitlines() == ["https://new.net/series/1", "https://other.com/x"]
    assert rt._replace_domain("old.com", "new.net", force=True)["problem"].startswith("No task")


def test_new_chapters_are_named_per_series():
    run = {"items": [{"status": "done", "files": 5, "folder": "/d/site/Solo Hero/c088"},
                     {"status": "done", "files": 4, "folder": "/d/site/Solo Hero/c089"},
                     {"status": "skipped", "files": 0, "folder": "/d/site/Solo Hero/c087"},
                     {"status": "done", "files": 3, "folder": "/d/site/Other/c010"}]}
    new = rt._new_chapters(run)
    assert new == {"Solo Hero": ["c088", "c089"], "Other": ["c010"]}
    assert rt._new_chapters_text(new) == "Other: c010. Solo Hero: c088, c089."
    assert "and 2 more" in rt._new_chapters_text({"S": [f"c{n:03}" for n in range(8)]})


def test_quiet_series_are_skipped_on_scheduled_runs(tmp_path):
    tf = _make_task(str(tmp_path), "t", ["https://a.com/s/1", "https://a.com/s/2"])
    long_ago = (dt.date.today() - dt.timedelta(days=400)).isoformat()
    (tmp_path / "t" / rt.ACTIVITY_FILE).write_text(json.dumps({"https://a.com/s/1": long_ago}))
    file, skipped = rt._reading_run_input(tf, "urls.txt", 6)
    assert (file, skipped) == (rt.STALE_RUN_INPUT, 1)
    assert (tmp_path / "t" / file).read_text().split() == ["https://a.com/s/2"]
    assert rt._quiet_links(tf, 0) == []


def test_record_series_notes_activity_and_links(tmp_path):
    tf = _make_task(str(tmp_path), "t", [])
    run = {"items": [{"url": "u1", "files": 0, "_dirs": ["/d/site/Series One/c001"]},
                     {"url": "u2", "files": 2, "_dirs": ["/d/site/Series Two/c005"]}]}
    rt._record_series(tf, run)
    activity = json.loads((tmp_path / "t" / rt.ACTIVITY_FILE).read_text())
    assert set(activity) == {"u1", "u2"}                            # new links start their clock today
    links = json.loads((tmp_path / "t" / rt.SERIES_FILE).read_text())
    assert links == {"Series One": "u1", "Series Two": "u2"}


def test_missing_chapters_and_refetch_file(tmp_path):
    tf = _make_task(str(tmp_path), "t", [])
    dest = tmp_path / "dl"
    series = dest / "site" / "Series"
    series.mkdir(parents=True)
    for name in ("Series c001.cbz", "Series c002.cbz", "c005", "Series c005.5.cbz"):
        (series / name).mkdir() if "." not in name else (series / name).write_bytes(b"z")
    (tmp_path / "t" / "command.txt").write_text(f'gallery-dl -d "{dest.as_posix()}" --input-file urls.txt')
    (tmp_path / "t" / rt.SERIES_FILE).write_text(json.dumps({"Series": "https://a.com/s/1"}))
    (tmp_path / "t" / rt.READING_FILE).write_text(json.dumps({"groups": "Team A"}))
    got = rt._missing_chapters(tf)
    assert got == [{"series": "Series", "missing": [3, 4], "have": 3, "url": "https://a.com/s/1"}]
    assert rt._write_refetch_input(tf, "Series", [4, 3]) == rt.REFETCH_FILE
    lines = (tmp_path / "t" / rt.REFETCH_FILE).read_text().splitlines()
    assert lines[1:] == ["-extractor.archive=null", "https://a.com/s/1"]
    expr = json.loads(lines[0].split("=", 1)[1])
    assert _eval_filter(expr, chapter=3, group="Team A") and not _eval_filter(expr, chapter=5, group="Team A")
    assert not _eval_filter(expr, chapter=3, group="Other")         # the preferred groups still apply
    assert rt._write_refetch_input(tf, "Unknown", [1]) == ""


def test_comicinfo_gets_direction_and_series_details():
    details = {"summary": "A hero.", "genres": ["Action", "Fantasy"], "status": "FINISHED", "chapters": 120,
               "url": "https://anilist.co/manga/1"}
    xml = lib._comicinfo_xml({"manga": "Hero", "chapter": 3}, "https://a.com/s/1", 10, "rtl", details)
    assert "<Manga>YesAndRightToLeft</Manga>" in xml and "<Summary>A hero.</Summary>" in xml
    assert "<Genre>Action, Fantasy</Genre>" in xml and "<Count>120</Count>" in xml
    assert "<Web>https://a.com/s/1,https://anilist.co/manga/1</Web>" in xml
    plain = lib._comicinfo_xml({"manga": "Hero"}, "", 1)
    assert "<Manga>" not in plain and "<Summary>" not in plain
    ongoing = lib._comicinfo_xml({"manga": "Hero"}, "", 1, "", dict(details, status="RELEASING"))
    assert "<Count>" not in ongoing                                 # the total isn't known until it ends


def test_series_details_are_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(seriesinfo, "CACHE_FILE", str(tmp_path / "cache.json"))
    asked = []
    monkeypatch.setattr(seriesinfo, "_ask_anilist", lambda s: asked.append(s) or {"title": s, "summary": "x"})
    assert seriesinfo._series_details("Hero")["summary"] == "x"
    assert seriesinfo._series_details(" hero ")["summary"] == "x"   # same series, answered from the cache
    assert asked == ["Hero"]
    monkeypatch.setattr(seriesinfo, "_ask_anilist", lambda s: None)  # offline: nothing cached, nothing breaks
    assert seriesinfo._series_details("Other") == {}
    assert "other" not in json.loads((tmp_path / "cache.json").read_text())
    assert seriesinfo._plain("Line<br>two <i>it</i>") == "Line\ntwo it"


def test_unreachable_site_suggests_replace_domain():
    log = ("[example][error] HttpError: NameResolutionError for 'https://www.old.com/series/1'\n")
    msg = logparse._site_unreachable(log)
    assert "old.com couldn't be reached" in msg and "Replace domain" in msg
    assert logparse._site_unreachable("[example][error] HttpError: '404 Not Found'") == ""


def test_task_form_saves_reading_options_and_missing_chapters_api(tmp_path):
    import shutil
    from ssr import common, engine, web
    web.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    client = web.app.test_client()
    tf = os.path.join(common.TASKS_ROOT, "series-test")
    try:
        client.post("/tasks", data={"name": "Series test", "urls": "https://example.com/s/1",
                                    "reading_direction": "rtl", "reading_groups": "Team A"})
        assert engine._task_info("series-test")["reading"] == {"direction": "rtl", "groups": "Team A"}
        r = client.get("/api/tasks/series-test/missing-chapters")
        assert r.status_code == 200 and r.get_json() == {"series": []}
        assert client.get("/api/tasks/no-such-task/missing-chapters").status_code == 404
    finally:
        web.app.config["WTF_CSRF_ENABLED"] = True
        shutil.rmtree(tf, ignore_errors=True)
