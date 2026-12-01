"""A series link downloads many chapters: the after-run steps must see every chapter, not just the first."""
from ssr import logparse


def test_each_chapter_folder_of_a_series_link_is_its_own_gallery(tmp_path):
    series = tmp_path / "Series"
    for ch in ("c001", "c002", "c003"):
        (series / ch).mkdir(parents=True)
        (series / ch / "info.json").write_text("{}")
    (series / "c001.cbz").write_bytes(b"zip")
    (series / "c002.cbz").write_bytes(b"zip")
    (series / "c003" / "page_01.jpg").write_bytes(b"img")      # c003 was cut off: pages left, no archive
    dirs = [str(series / c) for c in ("c001", "c002", "c003")]
    item = {"url": "https://example.com/series/1", "status": "failed", "folder": dirs[0],
            "pack": {"name": "c001.cbz", "size": 3, "exists": True}, "_dirs": dirs,
            "_files": [d + "/page_01.jpg" for d in dirs]}
    got = logparse._run_galleries({"items": [item]})
    assert [(g["pack"]["name"], g["status"]) for g in got] == [("c001.cbz", "done"), ("c002.cbz", "done"),
                                                               ("c003.cbz", "failed")]


def test_single_gallery_links_are_unchanged():
    item = {"url": "u", "status": "done", "folder": "f", "pack": None, "_dirs": ["f"], "_files": []}
    assert logparse._run_galleries({"items": [item]}) == [item]
