"""Organise & tag: which files it touches, tagging, age rating, artist folders. The site lookup is faked."""
import os

import pytest

from conftest import make_cbz
from ssr import library as lib

SOURCES = {"gallerysite": "https://gallery.example/g/{id}/"}


@pytest.fixture
def lookups(monkeypatch):
    """Replace the real site lookup; returns the list of URLs that were looked up."""
    seen = []

    def fake_lookup(url):
        seen.append(url)
        return {"title": "Some Title [English]", "artist": ["some artist"], "tags": ["tag one", "tag two"]}

    monkeypatch.setattr(lib, "_gallery_lookup", fake_lookup)
    return seen


def test_source_url_from_comicinfo_or_file_name(library):
    comics, settings = library
    settings(organise_sources=SOURCES)
    linked = make_cbz(comics / "a.cbz", "<ComicInfo><Web>https://x.example/1</Web></ComicInfo>")
    assert lib._source_url(linked, lib._comicinfo_read(linked)) == "https://x.example/1"
    by_name = make_cbz(comics / "777 Title.cbz", pages=("gallerysite_777_001.jpg",))
    assert lib._source_url(by_name, {}) == "https://gallery.example/g/777/"


def test_organise_source_matches_by_host(library):
    _, settings = library
    settings(organise_sources=SOURCES)
    assert lib._organise_source("https://gallery.example/g/5/") == "gallerysite"
    assert lib._organise_source("https://other.example/manga/x") == ""


def test_artist_folder_is_safe_for_windows():
    assert lib._artist_folder({"Writer": 'A:B/C*"D", Second'}) == "A_B_C__D_"   # : / * " each become _
    assert lib._artist_folder({}) == "_No artist"


def test_full_run_tags_rates_and_sorts_gallery_files(library, lookups):
    comics, settings = library
    settings(organise_sources=SOURCES, organise_age_rating={"gallerysite": "X18+"})
    gallery = make_cbz(comics / "777 Some Title [some artist] English.cbz",
                       "<ComicInfo><Web>https://gallery.example/g/777/</Web></ComicInfo>")
    lib._organise_library(full=True)
    moved = comics / "some artist" / os.path.basename(gallery)
    info = lib._comicinfo_read(str(moved))
    assert lookups == ["https://gallery.example/g/777/"]
    assert info["Writer"] == "some artist" and info["Tags"] == "tag one, tag two"
    assert info["AgeRating"] == "X18+" and info["Notes"] == lib.ORGANISE_MARK


def test_files_from_other_sites_are_left_alone(library, lookups):
    """Regression (1.4.1): series chapters from a site not in organise_sources must never be moved."""
    comics, settings = library
    settings(organise_sources=SOURCES, organise_age_rating={"gallerysite": "X18+"})
    chapter = make_cbz(comics / "Series Name" / "c001.cbz",
                       "<ComicInfo><Web>https://other.example/manga/series</Web><Writer>Someone</Writer></ComicInfo>")
    before = open(chapter, "rb").read()
    lib._organise_library(full=True)
    assert os.path.exists(chapter) and open(chapter, "rb").read() == before
    assert lookups == []


def test_age_rating_backfill_needs_no_lookup_and_runs_once(library, lookups):
    comics, settings = library
    settings(organise_sources=SOURCES, organise_age_rating={"gallerysite": "X18+"})
    tagged = make_cbz(comics / "some artist" / "777 Title.cbz",
                      "<ComicInfo><Writer>some artist</Writer><Web>https://gallery.example/g/777/</Web>"
                      f"<Notes>{lib.ORGANISE_MARK}</Notes></ComicInfo>")
    lib._organise_library(full=True)
    info = lib._comicinfo_read(tagged)
    assert info["AgeRating"] == "X18+" and info["Notes"] == lib.ORGANISE_MARK
    assert list(info)[-1] == "Notes"   # Notes stays last
    assert lookups == []
    stamp = os.path.getmtime(tagged)
    lib._organise_library(full=True)   # second run: nothing left to do
    assert os.path.getmtime(tagged) == stamp
