"""ComicInfo.xml: building it, reading it, and replacing it inside a .cbz without touching the pages."""
import zipfile

from conftest import make_cbz
from ssr import library as lib


def test_meta_from_filename():
    m = lib._meta_from_filename("12345 (Comic Event) [Some Artist] A Good Title (Series) [English] {Group}")
    assert m == {"language": "English", "artist": ["Some Artist"], "title": "A Good Title (Series)"}


def test_comicinfo_xml_fields_escaping_and_empty_fields():
    xml = lib._comicinfo_xml({"title": "Tom & Jerry <1>", "artist": ["A"], "tags": ["x", "y"],
                              "language": "japanese"}, url="https://example.com/g/1/", pages=7)
    assert "<Title>Tom &amp; Jerry &lt;1&gt;</Title>" in xml
    assert "<Writer>A</Writer>" in xml and "<Tags>x, y</Tags>" in xml
    assert "<LanguageISO>ja</LanguageISO>" in xml and "<PageCount>7</PageCount>" in xml
    assert "<Characters>" not in xml   # empty fields are left out


def test_put_comicinfo_never_overwrites(tmp_path):
    cbz = make_cbz(tmp_path / "a.cbz", comicinfo="<ComicInfo><Title>old</Title></ComicInfo>")
    assert lib._put_comicinfo(cbz, "<ComicInfo><Title>new</Title></ComicInfo>") is False
    assert lib._comicinfo_read(cbz)["Title"] == "old"


def _pages(path):
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        return {n: z.read(n) for n in z.namelist() if not n.lower().endswith(".xml")}


def test_replace_when_comicinfo_is_last_entry(tmp_path):
    cbz = make_cbz(tmp_path / "a.cbz", comicinfo="<ComicInfo><Title>old</Title></ComicInfo>")
    before = _pages(cbz)
    lib._comicinfo_replace(cbz, lib._comicinfo_from_fields({"Title": "new", "AgeRating": "X18+"}))
    assert lib._comicinfo_read(cbz) == {"Title": "new", "AgeRating": "X18+"}
    assert _pages(cbz) == before
    with zipfile.ZipFile(cbz) as z:
        assert [n for n in z.namelist() if n == "ComicInfo.xml"] == ["ComicInfo.xml"]   # exactly one


def test_replace_when_comicinfo_is_not_last(tmp_path):
    path = tmp_path / "b.cbz"
    with zipfile.ZipFile(path, "w") as z:   # ComicInfo first, pages after: the slow (rebuild) path
        z.writestr("ComicInfo.xml", "<ComicInfo><Title>old</Title></ComicInfo>")
        z.writestr("p1.jpg", b"one")
    lib._comicinfo_replace(str(path), lib._comicinfo_from_fields({"Title": "new"}))
    assert lib._comicinfo_read(str(path)) == {"Title": "new"}
    assert _pages(str(path)) == {"p1.jpg": b"one"}


def test_read_returns_empty_for_missing_or_broken(tmp_path):
    assert lib._comicinfo_read(make_cbz(tmp_path / "none.cbz")) == {}
    bad = tmp_path / "bad.cbz"
    bad.write_bytes(b"not a zip")
    assert lib._comicinfo_read(str(bad)) == {}
