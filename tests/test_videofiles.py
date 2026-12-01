"""Video tasks after a run: removing videos past "keep newest N", Jellyfin files, and .m3u8 playlist files."""
import json

from ssr import common, videofiles as vf


def _make(folder, names):
    """Create small placeholder files."""
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        (folder / n).write_text("x", encoding="utf-8")


def test_playlist_file_lists_downloads_in_playlist_order(tmp_path):
    folder = tmp_path / "Music" / "Road_ Trip"
    _make(folder, ["Song A [a].mp3", "Song B [b].mp3", "notes.txt"])
    playlists = [{"title": "Road: Trip", "folder": ["Music", "Road_ Trip"], "ids": ["b", "missing", "a"]}]
    assert vf._write_vlc_playlists(playlists, str(tmp_path)) == 1
    m3u = (folder / "Road_ Trip.m3u8").read_text(encoding="utf-8").splitlines()
    assert m3u == ["#EXTM3U", "#PLAYLIST:Road: Trip", "#EXTINF:-1,Song B", "Song B [b].mp3",
                   "#EXTINF:-1,Song A", "Song A [a].mp3"]


def test_keep_newest_removes_only_older_listed_videos(tmp_path):
    folder = tmp_path / "News" / "Chan"
    _make(folder, ["2026-12-01 New [c].mp4", "2026-11-30 Mid [b].mp4", "2026-11-01 Old [a].mp4",
                   "2026-11-01 Old [a].nfo", "2026-11-01 Old [a]-thumb.jpg", "My notes [zz].txt", "poster.jpg"])
    playlists = [{"folder": ["News", "Chan"], "ids": ["c", "b", "a"], "keep": 2}]
    assert vf._prune_old_videos(playlists, str(tmp_path)) == 3   # video a and its two side files
    left = sorted(p.name for p in folder.iterdir())
    assert left == ["2026-11-30 Mid [b].mp4", "2026-12-01 New [c].mp4", "My notes [zz].txt", "poster.jpg"]


def test_jellyfin_files_from_video_details(tmp_path):
    root = tmp_path / "Cooking"
    info = {"id": "abc", "title": "Pie & Mash", "description": "How to <bake>", "upload_date": "20261201",
            "duration": 600, "channel": "Chef", "extractor_key": "Example"}
    _make(root, ["2026-12-01 Pie [abc].mp4", "2026-12-01 Pie [abc].jpg"])
    common.write_text(str(root / "2026-12-01 Pie [abc].info.json"), json.dumps(info))
    assert vf._write_jellyfin_files(str(root)) == 1
    nfo = (root / "2026-12-01 Pie [abc].nfo").read_text(encoding="utf-8")
    assert "<title>Pie &amp; Mash</title>" in nfo and "<aired>2026-12-01</aired>" in nfo
    assert "How to &lt;bake&gt;" in nfo and "<runtime>10</runtime>" in nfo
    assert not (root / "2026-12-01 Pie [abc].info.json").exists()     # turned into the .nfo
    assert (root / "2026-12-01 Pie [abc]-thumb.jpg").exists() and (root / "poster.jpg").exists()
    assert "<studio>Chef</studio>" in (root / "tvshow.nfo").read_text(encoding="utf-8")
