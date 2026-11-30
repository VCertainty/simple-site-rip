"""Chapter files named after their series, and "move to" keeping a series' folders.

Before 1.5.0 a manga chapter came out as "c001.cbz" and "move to" dropped its folders, so chapters of
different series landed side by side in one folder and clashed.
"""
import json
import os
import shutil

import pytest

from conftest import make_cbz
from ssr import common, engine, library as lib


def test_series_file_name():
    chapter = {"manga": "Some Series", "chapter": 1, "chapter_minor": ""}
    assert lib._series_file_name("c001.cbz", chapter) == "Some Series c001.cbz"
    assert lib._series_file_name("Some Series c001.cbz", chapter) == ""   # already named
    assert lib._series_file_name("123 Title.cbz", {"title": "Title"}) == ""   # a single gallery
    assert lib._series_file_name("c001.cbz", {"manga": 'Bad: "Name"?', "chapter": 1}) == "Bad Name c001.cbz"


def test_comicinfo_for_a_chapter_has_series_and_number():
    xml = lib._comicinfo_xml({"manga": "Some Series", "chapter": 12, "chapter_minor": ".5", "title": ""})
    assert "<Series>Some Series</Series>" in xml and "<Number>12.5</Number>" in xml


def test_moved_path_keeps_series_folders_only():
    root = os.path.join("D:" + os.sep, "dl")
    assert engine._moved_path(os.path.join(root, "site", "Series", "c001.cbz"), root) == \
        os.path.join("site", "Series", "c001.cbz")
    assert engine._moved_path(os.path.join(root, "site", "123 Gallery.cbz"), root) == "123 Gallery.cbz"
    assert engine._moved_path(os.path.join("E:" + os.sep, "x", "y", "z.cbz"), root) == "z.cbz"   # elsewhere


@pytest.fixture
def chapter_run(tmp_path, library):
    """A finished task that downloaded chapter 1 of 'Some Series' as a .cbz, with "move to" set."""
    dl = tmp_path / "dl"
    chapter_dir = dl / "site" / "Some Series" / "c001"
    chapter_dir.mkdir(parents=True)
    make_cbz(str(chapter_dir) + ".cbz")
    (chapter_dir / "info.json").write_text(json.dumps({"manga": "Some Series", "chapter": 1, "chapter_minor": ""}))
    tf = os.path.join(common.TASKS_ROOT, "chapter-task")
    os.makedirs(tf, exist_ok=True)
    cmd = f"gallery-dl --destination {dl.as_posix()} --cbz --input-file urls.txt"
    common.write_text(os.path.join(tf, "command.txt"), cmd)
    common.write_text(os.path.join(tf, "urls.txt"), "https://example.com/manga/some-series\n")
    common.write_text(os.path.join(tf, "move_to.txt"), (tmp_path / "finished").as_posix())
    common.write_text(os.path.join(tf, "logs.txt"),
                      f"==== Run at 2026-01-01T10:00:00 ====\n$ {cmd}\n\n"
                      f"[1/1] https://example.com/manga/some-series\n{(chapter_dir / '001.jpg').as_posix()}\n")
    yield tf, tmp_path
    shutil.rmtree(tf, ignore_errors=True)


def test_chapter_is_renamed_then_moved_into_its_series_folder(chapter_run):
    tf, tmp = chapter_run
    renamed = lib._add_comicinfo(tf)
    assert list(map(os.path.basename, renamed.values())) == ["Some Series c001.cbz"]
    engine._move_finished(tf, renamed)
    moved = tmp / "finished" / "site" / "Some Series" / "Some Series c001.cbz"
    assert moved.exists()
    assert lib._comicinfo_read(str(moved))["Series"] == "Some Series"


def test_series_names_setting_off_keeps_the_old_name(chapter_run, library):
    tf, tmp = chapter_run
    library[1](series_names=False)
    assert lib._add_comicinfo(tf) == {}
    engine._move_finished(tf, {})
    assert (tmp / "finished" / "site" / "Some Series" / "c001.cbz").exists()
