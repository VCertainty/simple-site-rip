"""Tasks on disk: reading a task folder, progress and failed URLs from the log, start refusals."""
import shutil
import os

import pytest

from ssr import common, engine, logparse

LOG = """
==== Run at 2026-01-01T10:00:00 ====
$ gallery-dl --input-file urls.txt

[1/3] https://example.com/a
D:/downloads/a/001.jpg
[2/3] https://example.com/b
[gallery][error] HttpError: 404 Not Found
[3/3] https://example.com/c
D:/downloads/c/001.jpg
"""


@pytest.fixture
def task():
    """A task folder 'test-task' with a name, URLs and a log. Removed afterwards."""
    tf = os.path.join(common.TASKS_ROOT, "test-task")
    os.makedirs(tf, exist_ok=True)
    common.write_text(os.path.join(tf, "name.txt"), "Test task")
    common.write_text(os.path.join(tf, "urls.txt"), "https://example.com/a\nhttps://example.com/b\nhttps://example.com/c\n")
    common.write_text(os.path.join(tf, "logs.txt"), LOG)
    engine._invalidate_task_cache()
    yield tf
    shutil.rmtree(tf, ignore_errors=True)
    engine._invalidate_task_cache()


def test_task_info_reads_the_folder(task):
    t = next(t for t in engine.load_tasks() if t["slug"] == "test-task")
    assert t["name"] == "Test task" and t["url_count"] == 3 and t["status"] == "idle"
    open(os.path.join(task, "paused"), "w").close()
    assert engine._task_info("test-task")["status"] == "paused"


def test_progress_and_failed_urls_from_log(task):
    assert logparse._task_progress(task) == {"done": 3, "total": 3, "url": "https://example.com/c"}
    assert logparse._failed_urls(task) == ["https://example.com/b"]


def test_start_refuses_missing_and_paused_tasks(task):
    assert engine._start_task("no-such-task") == (False, "Task not found.")
    open(os.path.join(task, "paused"), "w").close()
    ok, msg = engine._start_task("test-task")
    assert not ok and "paused" in msg
    assert not os.path.exists(os.path.join(task, "lock"))


def test_start_refuses_a_task_that_is_already_running(task):
    open(os.path.join(task, "lock"), "w").close()   # what a running task has
    assert engine._start_task("test-task") == (False, "Task is already running.")


def test_duplicate_keeps_video_and_reading_settings(task):
    """A copied video task stays a video task (kind.txt + video.json), and reading / move-to settings come along."""
    from ssr import web
    settings = {"kind.txt": "video", "video.json": '{"quality": "best"}',
                "reading.json": '{"direction": "rtl", "groups": ""}', "move_to.txt": "E:/Somewhere"}
    for fname, value in settings.items():
        common.write_text(os.path.join(task, fname), value)
    web.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    copy = os.path.join(common.TASKS_ROOT, "test-task-copy")
    try:
        web.app.test_client().post("/tasks/test-task/action", data={"action": "duplicate"})
        for fname, value in settings.items():
            assert common.read_text(os.path.join(copy, fname)) == value, fname
    finally:
        web.app.config["WTF_CSRF_ENABLED"] = True
        shutil.rmtree(copy, ignore_errors=True)
        engine._invalidate_task_cache()


def test_duplicate_note_names_other_tasks(task):
    note = engine._duplicate_note(["https://example.com/a/", "https://new.example/x"], exclude=set())
    assert note == "1 of these URLs are already in other tasks: Test task (1)."
    assert engine._duplicate_note(["https://example.com/a"], exclude={"test-task"}) == ""
