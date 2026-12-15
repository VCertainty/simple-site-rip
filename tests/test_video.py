"""Video & audio tasks: the yt-dlp options built from a task's settings, saving a video task, and link detection."""
import json
import os
import shutil

import pytest

from ssr import common, engine, videotools as vt, web


@pytest.fixture
def client():
    """A test client with CSRF off, so forms can be posted directly."""
    web.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    yield web.app.test_client()
    web.app.config["WTF_CSRF_ENABLED"] = True


def test_quality_cap_prefers_h264_mp4():
    args = vt._ytdlp_args({"quality": "720", "mode": "both", "subtitles": False, "playlist": True})
    sort = args[args.index("-S") + 1]
    assert sort.startswith("res:720,") and "vcodec:h264" in sort
    assert "--merge-output-format" in args and "--no-playlist" not in args and "--ignore-errors" in args
    assert args[args.index("--concurrent-fragments") + 1] == str(vt.VIDEO_FRAGMENTS_AT_ONCE)


def test_best_quality_has_no_resolution_cap():
    args = vt._ytdlp_args({"quality": "best", "mode": "both", "subtitles": False, "playlist": True})
    assert not args[args.index("-S") + 1].startswith("res:")


def test_video_only_has_no_sound_track():
    args = vt._ytdlp_args({"quality": "720", "mode": "video", "subtitles": False, "playlist": True})
    assert args[args.index("-f") + 1] == "bv" and "--remux-video" in args and "-x" not in args


def test_tasks_saved_with_the_old_audio_switch_still_load(tmp_path):
    common.write_text(str(tmp_path / "video.json"), json.dumps({"quality": "720", "audio_only": True}))
    opts = vt._task_video_options(str(tmp_path))
    assert opts["mode"] == "audio" and "audio_only" not in opts


def test_audio_only_makes_mp3_and_ignores_subtitles():
    args = vt._ytdlp_args({"quality": "1080", "mode": "audio", "subtitles": True, "playlist": True})
    assert args[args.index("--audio-format") + 1] == "mp3" and "-x" in args
    assert args[args.index("--audio-quality") + 1] == "192K"          # the default level, medium
    assert "--embed-subs" not in args and "--merge-output-format" not in args


@pytest.mark.parametrize("level,kbps", [("low", "128K"), ("medium", "192K"), ("high", "320K")])
def test_audio_only_mp3_bitrates(level, kbps):
    args = vt._ytdlp_args({"quality": "1080", "mode": "audio", "audio": level, "playlist": True})
    assert args[args.index("--audio-quality") + 1] == kbps


def test_lossless_audio_is_never_converted():
    args = vt._ytdlp_args({"quality": "1080", "mode": "audio", "audio": "lossless", "playlist": True})
    assert args[args.index("--audio-format") + 1] == "best" and "--audio-quality" not in args
    assert args[args.index("-S") + 1].startswith("acodec")              # FLAC/ALAC/WAV first if the site has them


@pytest.mark.parametrize("level,expect", [("low", "abr:64,"), ("medium", "abr:160,"), ("high", ",abr,"),
                                          ("lossless", ",acodec,abr,")])
def test_video_sound_level_picks_the_audio_stream(level, expect):
    args = vt._ytdlp_args({"quality": "1080", "mode": "both", "audio": level, "playlist": True})
    assert expect in args[args.index("-S") + 1] and "--audio-format" not in args   # a video's sound is never converted


def test_single_video_and_subtitles():
    args = vt._ytdlp_args({"quality": "1080", "mode": "both", "subtitles": True, "playlist": False})
    assert "--no-playlist" in args and "--embed-subs" in args


def test_gallery_dl_options_send_links_to_ytdlp_into_the_task_folder():
    args = vt._video_gdl_args_for(vt.TASK_VIDEO_DEFAULTS, "My Playlist")
    joined = " ".join(args)
    assert "extractor.ytdl.enabled=true" in joined and "extractor.ytdl.generic=false" in joined
    assert "extractor.ytdl.directory=" + json.dumps(["My Playlist"]) in args
    # the same yt-dlp settings reach both the listing and the download step
    assert any(a.startswith("extractor.ytdl.cmdline-args=") for a in args)
    assert any(a.startswith("downloader.ytdl.cmdline-args=") for a in args)


def test_form_options_are_limited_to_allowed_values():
    opts = vt._clean_video_options({"video_quality": "99999", "video_playlist": "1", "video_mode": "dance",
                                    "video_sub_langs": "en, xx!!, pt-BR", "video_min_minutes": "-5",
                                    "video_after_date": "yesterday", "video_keep_newest": "abc"})
    assert opts["quality"] == vt.TASK_VIDEO_DEFAULTS["quality"] and opts["mode"] == "both"
    assert opts["sub_langs"] == "en,pt-BR"                       # the bad code is dropped
    assert opts["min_minutes"] == 0 and opts["after_date"] == "" and opts["keep_newest"] == 0
    assert opts["playlist"] is True and opts["sponsor_marks"] is False   # unticked boxes are off


def test_tags_cover_and_sponsor_chapters_need_ffmpeg(monkeypatch):
    monkeypatch.setattr(vt.os.path, "exists", lambda p: True)    # pretend the video tools are installed
    args = vt._ytdlp_args(dict(vt.TASK_VIDEO_DEFAULTS))
    assert "--embed-thumbnail" in args and "--embed-metadata" in args and "--embed-chapters" in args
    assert args[args.index("--sponsorblock-mark") + 1] == "all" and "--sponsorblock-remove" not in args
    monkeypatch.setattr(vt.os.path, "exists", lambda p: False)
    assert "--embed-thumbnail" not in vt._ytdlp_args(dict(vt.TASK_VIDEO_DEFAULTS))


def test_audio_extras_split_and_loudness():
    opts = dict(vt.TASK_VIDEO_DEFAULTS, mode="audio", split_chapters=True, normalize=True)
    args = vt._ytdlp_args(opts)
    assert "loudnorm" in args[args.index("--postprocessor-args") + 1]
    assert "--split-chapters" not in args          # SSR splits after the run (videofiles), see there why
    lossless = vt._ytdlp_args(dict(opts, audio="lossless"))
    assert "--postprocessor-args" not in lossless                 # lossless is never re-encoded


def test_subtitle_languages_and_automatic_ones():
    args = vt._ytdlp_args(dict(vt.TASK_VIDEO_DEFAULTS, subtitles=True, sub_langs="en,ja", auto_subs=True))
    assert args[args.index("--sub-langs") + 1] == "en.*,ja.*" and "--write-auto-subs" in args


def test_video_files_start_with_the_upload_date_music_does_not():
    assert vt._filename_format({"mode": "both"}).startswith("{upload_date:?/ /D%Y%m%d/%Y-%m-%d}")
    assert vt._filename_format({"mode": "audio"}) == "{title[:150]} [{id}].{extension}"


def test_playlist_filter_skips_shorts_live_short_and_old_videos():
    flt = vt._playlist_filter(dict(vt.TASK_VIDEO_DEFAULTS, skip_live=True, min_minutes=5, after_date="2026-01-31"))
    ok = lambda **info: eval(flt, {}, info)   # how gallery-dl evaluates it: the video's details are the locals
    assert ok(media_type="video", duration=600, upload_date="20260301")
    assert not ok(media_type="short", duration=600, upload_date="20260301")
    assert not ok(media_type="livestream", duration=600, upload_date="20260301")
    assert not ok(media_type="video", duration=60, upload_date="20260301")
    assert not ok(media_type="video", duration=600, upload_date="20251231")
    assert ok()                                                 # another site without these details: kept
    assert vt._playlist_filter(dict(vt.TASK_VIDEO_DEFAULTS, skip_shorts=False)) == ""


def test_channel_listing_is_flattened():
    ids, urls = [], []
    vt._flatten_entries([{"entries": [{"id": "v1", "url": "u1"}, {"id": "v2", "url": "u2"}]},
                         {"entries": [{"id": "s1", "url": "u3"}, {"id": "v1", "url": "u1"}]}, None], ids, urls)
    assert ids == ["v1", "v2", "s1"] and urls == ["u1", "u2", "u3"]


def test_folder_name_is_made_safe(tmp_path):
    common.write_text(str(tmp_path / "name.txt"), 'Mix: "Best" / 2026?')
    assert vt._task_dir_name(str(tmp_path)) == "Mix_ _Best_ _ 2026_"


def test_each_playlist_link_gets_its_own_folder(tmp_path, monkeypatch):
    common.write_text(str(tmp_path / "name.txt"), "Music")
    common.write_text(str(tmp_path / "urls.txt"), "https://example.com/list/1\nhttps://example.com/video/2\n")
    found = {"https://example.com/list/1": {"title": "Road: Trip", "ids": ["b", "a"], "urls": ["ub", "ua"]}}
    monkeypatch.setattr(vt, "_probe_playlist", lambda url, cookies="": found.get(url, {}))
    assert vt._video_run_input(str(tmp_path), "urls.txt") == vt.VIDEO_RUN_INPUT
    lines = common.read_text(str(tmp_path / vt.VIDEO_RUN_INPUT)).splitlines()
    # the option lines apply to the playlist link only; the single video keeps the task folder, unfiltered
    assert lines == ["-extractor.ytdl.directory=" + json.dumps(["Music", "Road_ Trip"]),
                     "-extractor.ytdl.image-filter=" + json.dumps(vt._playlist_filter(vt.TASK_VIDEO_DEFAULTS)),
                     "https://example.com/list/1", "https://example.com/video/2"]


def test_keep_newest_fetches_only_the_first_videos(tmp_path, monkeypatch):
    common.write_text(str(tmp_path / "name.txt"), "News")
    common.write_text(str(tmp_path / "urls.txt"), "https://example.com/channel\n")
    common.write_text(str(tmp_path / "video.json"), json.dumps({"keep_newest": 2, "skip_shorts": False}))
    found = {"title": "Chan", "ids": ["c", "b", "a"], "urls": ["uc", "ub", "ua"]}
    monkeypatch.setattr(vt, "_probe_playlist", lambda url, cookies="": found)
    vt._video_run_input(str(tmp_path), "urls.txt")
    lines = common.read_text(str(tmp_path / vt.VIDEO_RUN_INPUT)).splitlines()
    folder = "-extractor.ytdl.directory=" + json.dumps(["News", "Chan"])
    assert lines == [folder, "uc", folder, "ub"]                 # each kept video as its own link
    assert json.loads(common.read_text(str(tmp_path / vt.PLAYLISTS_FILE)))[0]["keep"] == 2


@pytest.mark.parametrize("url", ["", "not a link", "ftp://example.com/x", "https://example.com/some/page"])
def test_unknown_links_are_not_videos(url):
    assert vt._is_video_url(url) is False


def test_saving_a_video_task(client):
    r = client.post("/tasks", data={"name": "Vid test", "urls": "https://example.com/watch/1", "kind": "video",
                                    "video_quality": "720", "video_mode": "audio", "move_to": "E:/Ignored"})
    assert r.status_code == 302
    tf = os.path.join(common.TASKS_ROOT, "vid-test")
    try:
        assert common.read_text(os.path.join(tf, "kind.txt")).strip() == "video"
        assert json.loads(common.read_text(os.path.join(tf, "video.json")))["mode"] == "audio"
        assert not os.path.exists(os.path.join(tf, "move_to.txt"))    # moving is a reading-task option
        info = engine._task_info("vid-test")
        assert info["kind"] == "video" and info["video"]["quality"] == "720"
        assert "videos" in info["destination"]                       # the video folder, not the reading one
    finally:
        shutil.rmtree(tf, ignore_errors=True)
        engine._invalidate_task_cache()


def test_reading_task_has_no_video_files(client):
    client.post("/tasks", data={"name": "Read test", "urls": "https://example.com/g/1"})
    tf = os.path.join(common.TASKS_ROOT, "read-test")
    try:
        assert engine._task_info("read-test")["kind"] == "reading"
        assert not os.path.exists(os.path.join(tf, "kind.txt")) and not os.path.exists(os.path.join(tf, "video.json"))
    finally:
        shutil.rmtree(tf, ignore_errors=True)
        engine._invalidate_task_cache()


def test_video_tasks_print_download_progress(tmp_path):
    """A video task's gallery-dl gets the custom output mode that prints '[progress] N% ...' lines."""
    (tmp_path / "name.txt").write_text("My task", encoding="utf-8")
    args = vt._video_gdl_args(str(tmp_path))
    assert "output.mode=" + json.dumps(vt.PROGRESS_OUTPUT) in args and "output.shorten=false" in args
