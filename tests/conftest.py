"""Shared test set-up.

Importing app.py (the entry point) starts the app's background jobs, so before the import every folder it uses (config,
tasks, downloads, and even the Windows user folder used for "Start with Windows") is pointed at a
temporary directory. The tests can never touch a real install.

Run:  python -m pip install -r requirements-dev.txt   then   python -m pytest
"""
import json
import os
import sys
import tempfile
import zipfile

import pytest

_TMP = tempfile.mkdtemp(prefix="ssr-tests-")
for name, sub in (("SSR_ROOT", ""), ("CONFIG_DIR", "config"), ("TASKS_DIR", "tasks"),
                  ("DOWNLOADS_DIR", "downloads"), ("USERPROFILE", "home"), ("HOME", "home")):
    path = os.path.join(_TMP, sub)
    os.makedirs(path, exist_ok=True)
    os.environ[name] = path.replace("\\", "/").rstrip("/")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import app  # noqa: E402,F401  (must come after the environment is set; builds the app and starts its jobs)
from ssr import engine, library as lib  # noqa: E402

engine._scheduler.shutdown(wait=False)   # no background jobs while testing


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A comics folder plus a library.json that points at it. Returns (comics_folder, write_settings)."""
    comics = tmp_path / "comics"
    comics.mkdir()

    def write_settings(**extra):
        s = {"comicinfo": True, "comics_folder": str(comics).replace("\\", "/")}
        s.update(extra)
        with open(lib.LIBRARY_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f)

    write_settings()
    monkeypatch.setattr(lib, "ORGANISE_GAP_S", 0)
    yield comics, write_settings
    os.remove(lib.LIBRARY_FILE)


def make_cbz(path, comicinfo=None, pages=("site_1_001.jpg", "site_1_002.jpg")):
    """A small .cbz with fake pages and, optionally, a ComicInfo.xml as the last entry."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for p in pages:
            z.writestr(p, b"\xff\xd8 fake image " + p.encode())
        if comicinfo is not None:
            z.writestr("ComicInfo.xml", comicinfo)
    return str(path)
