"""The task form and Quick Download: schedules (weekday numbers, monthly runs), the default command, the
"gallery-dl options" switch, and Quick Download's chapter page names."""
import datetime as dt
import json
import os

import pytest
from gallery_dl import formatter, util

from ssr import common, engine, routes_quick, web


@pytest.fixture
def client():
    web.app.config["TESTING"] = True
    return web.app.test_client()


def _next(trigger, after):
    """The next time a scheduler trigger fires after a (naive, local) time."""
    return trigger.get_next_fire_time(None, after.astimezone()).replace(tzinfo=None)


def test_cron_weekday_numbers_mean_what_they_mean_in_cron():
    monday = dt.datetime(2026, 11, 30, 12, 0)
    # cron 0 = Sunday; APScheduler alone would read it as Monday and run a day early.
    assert _next(engine._cron_trigger("0 15 * * 0"), monday) == dt.datetime(2026, 12, 6, 15, 0)
    assert _next(engine._cron_trigger("0 15 * * 7"), monday) == dt.datetime(2026, 12, 6, 15, 0)
    assert _next(engine._cron_trigger("0 15 * * 1-5"), monday) == dt.datetime(2026, 11, 30, 15, 0)
    assert _next(engine._cron_trigger("*/30 * * * *"), monday + dt.timedelta(minutes=1)) == dt.datetime(2026, 11, 30, 12, 30)


def test_monthly_schedule_is_the_first_ticked_weekday():
    """'1-7 * sun' = the first Sunday of the month: the scheduler and the shown next run must agree."""
    monday = dt.datetime(2026, 11, 30, 12, 0)
    first_sunday = dt.datetime(2026, 12, 6, 15, 0)
    assert _next(engine._cron_trigger("0 15 1-7 * sun"), monday) == first_sunday
    assert engine._next_run("0 15 1-7 * sun", monday) == first_sunday.isoformat()


def test_new_task_command_has_the_download_archive():
    assert "--download-archive archive.sqlite" in common.NEW_TASK_COMMAND
    assert common.NEW_TASK_COMMAND.endswith("--input-file urls.txt")


def test_gallery_dl_option_boxes_are_hidden_until_turned_on(client):
    assert b'data-flag="--no-skip"' not in client.get("/tasks").data
    common.write_text(engine.TASK_FORM_FILE, json.dumps({"show_gdl_options": True}))
    try:
        assert b'data-flag="--no-skip"' in client.get("/tasks").data
    finally:
        os.remove(engine.TASK_FORM_FILE)


def test_quick_download_uses_the_archive_and_chapter_names():
    cmd = routes_quick._quick_command("https://example.com/manga/1")
    assert cmd[-1] == "https://example.com/manga/1"
    assert cmd[cmd.index("--download-archive") + 1] == "archive.sqlite"
    assert cmd.count("-o") == 2


@pytest.mark.parametrize("kwdict, name", [
    ({"manga": "Bleach", "chapter": 1, "chapter_minor": "", "page": 1, "extension": "jpeg"}, "Bleach Chapter 1 Page 1.jpeg"),
    ({"manga": "Bleach", "chapter": 12, "chapter_minor": ".5", "page": 3, "extension": "png"}, "Bleach Chapter 12.5 Page 3.png"),
    ({"manga": "Bleach", "chapter": 2, "page": 4, "extension": "png"}, "Bleach Chapter 2 Page 4.png"),
    ({"title": "A single gallery", "gallery_id": 5, "extension": "jpg"}, None),   # keeps the site's own name
])
def test_quick_download_chapter_page_names(kwdict, name):
    """Checked with gallery-dl's own condition and format code, as used for the -o options."""
    (condition, fmt), = routes_quick.QUICK_NAMING["filename"].items()
    (_, folders), = routes_quick.QUICK_NAMING["directory"].items()
    matches = bool(util.compile_filter(condition)(kwdict))
    assert matches == (name is not None)
    if name:
        assert formatter.parse(fmt).format_map(kwdict) == name
        assert [formatter.parse(f).format_map(dict(kwdict, category="site")) for f in folders] == ["site", "Bleach"]
