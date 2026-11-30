"""Tasks on disk: reading a task folder, progress and failed URLs from the log, start refusals."""
import os

import pytest

from conftest import ssr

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
    tf = os.path.join(ssr.TASKS_ROOT, "test-task")
    os.makedirs(tf, exist_ok=True)
    ssr.write_text(os.path.join(tf, "name.txt"), "Test task")
    ssr.write_text(os.path.join(tf, "urls.txt"), "https://example.com/a\nhttps://example.com/b\nhttps://example.com/c\n")
    ssr.write_text(os.path.join(tf, "logs.txt"), LOG)
    ssr._invalidate_task_cache()
    yield tf
    ssr.shutil.rmtree(tf, ignore_errors=True)
    ssr._invalidate_task_cache()


def test_task_info_reads_the_folder(task):
    t = next(t for t in ssr.load_tasks() if t["slug"] == "test-task")
    assert t["name"] == "Test task" and t["url_count"] == 3 and t["status"] == "idle"
    open(os.path.join(task, "paused"), "w").close()
    assert ssr._task_info("test-task")["status"] == "paused"


def test_progress_and_failed_urls_from_log(task):
    assert ssr._task_progress(task) == {"done": 3, "total": 3, "url": "https://example.com/c"}
    assert ssr._failed_urls(task) == ["https://example.com/b"]


def test_start_refuses_missing_and_paused_tasks(task):
    assert ssr._start_task("no-such-task") == (False, "Task not found.")
    open(os.path.join(task, "paused"), "w").close()
    ok, msg = ssr._start_task("test-task")
    assert not ok and "paused" in msg
    assert not os.path.exists(os.path.join(task, "lock"))


def test_start_refuses_a_task_that_is_already_running(task):
    open(os.path.join(task, "lock"), "w").close()   # what a running task has
    assert ssr._start_task("test-task") == (False, "Task is already running.")


def test_duplicate_note_names_other_tasks(task):
    note = ssr._duplicate_note(["https://example.com/a/", "https://new.example/x"], exclude=set())
    assert note == "1 of these URLs are already in other tasks: Test task (1)."
    assert ssr._duplicate_note(["https://example.com/a"], exclude={"test-task"}) == ""
