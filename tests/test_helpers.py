"""Small pure helpers: names, command lines, portable paths, durations, safe UI values."""
from ssr import common, library as lib, logparse, web


def test_slugify_makes_safe_folder_names():
    assert common.slugify("My Art Feed!") == "my-art-feed"
    assert common.slugify("   ") == "task"
    assert len(common.slugify("x" * 200)) == 80


def test_is_valid_slug_blocks_path_tricks():
    assert common.is_valid_slug("my-task.2")
    for bad in ("", "..", "a/../b", "../etc", "C:\\x", "-starts-with-dash", "UPPER"):
        assert not common.is_valid_slug(bad), bad


def test_flag_value_reads_both_spellings():
    parts = ["gallery-dl", "-d", "D:/out", "--input-file=urls.txt"]
    assert logparse._flag_value(parts, ("-d", "--destination")) == "D:/out"
    assert logparse._flag_value(parts, ("-i", "--input-file")) == "urls.txt"
    assert logparse._flag_value(parts, ("--cbz",)) is None


def test_strip_flag_removes_flag_and_value():
    parts = ["gallery-dl", "--destination", "X", "--zip", "--destination=Y", "url"]
    assert logparse._strip_flag(parts, ("-d", "--destination")) == ["gallery-dl", "--zip", "url"]


def test_split_cmd_survives_unbalanced_quotes():
    assert logparse._split_cmd('gallery-dl -d "My Folder" url') == ["gallery-dl", "-d", "My Folder", "url"]
    assert logparse._split_cmd('gallery-dl "unclosed url') == ["gallery-dl", '"unclosed', "url"]


def test_portable_paths_round_trip():
    inside = common.APP_ROOT + "/downloads/art"
    stored = common._to_portable(inside)
    assert stored == "%APPDIR%/downloads/art"
    assert common._expand_root(stored) == inside
    assert common._to_portable("Z:/elsewhere") == "Z:/elsewhere"   # outside the app folder: left alone


def test_fmt_duration():
    assert [logparse._fmt_duration(s) for s in (5, 125, 7380)] == ["5s", "2m", "2h 3m"]


def test_as_list():
    assert lib._as_list(None) == [] and lib._as_list("a") == ["a"] and lib._as_list(["a", 1]) == ["a", "1"]


def test_ui_clean_rejects_values_that_could_break_out_of_css():
    s = web._ui_clean({"font": "custom", "font_custom": "x;}</style><script>", "text_on": "1",
                       "text": "red;background:url(x)", "scale": "999", "corners": "evil"})
    assert "font" not in s and "text" not in s and "corners" not in s
    assert s["scale"] == 140   # clamped
    ok = web._ui_clean({"text_on": "1", "text": "#AABBCC", "font": "Arial"})
    assert ok == {"text": "#aabbcc", "font": "Arial"}


def test_log_keeps_one_progress_line_per_percent(tmp_path):
    """yt-dlp's many progress reports become one log line per whole percent; the latest is saved for the
    Details tab while the file downloads, and removed when the next line (the finished file) comes."""
    import io
    lines = ["[progress] 0% 1.00MB of 100.00MB at 2.00MB/s", "[progress] 0% 1.50MB of 100.00MB at 2.00MB/s",
             "[progress] 1% 1.10MB of 100.00MB at 2.00MB/s", "[progress] -% 1.80MB at 2.00MB/s",
             "[progress] 1% 1.90MB of 100.00MB at 2.00MB/s",
             "[progress] 2% 2.00MB of 100.00MB at 2.00MB/s"]
    seen = []

    class Watch(io.BytesIO):
        """A stream that records the saved progress before handing out the line after the last progress one."""
        def readline(self, *a):
            line = super().readline(*a)
            if line.startswith(b"E:/"):
                seen.append(logparse._download_progress(str(tmp_path)))
            return line

    stream = Watch(("\n".join(lines) + "\nE:/videos/a.mp4\n").encode())
    log = io.StringIO()
    logparse._pump_output(stream, log, str(tmp_path / "run_events.jsonl"))
    assert [l for l in log.getvalue().splitlines() if l.startswith("[progress]")] == [lines[0], lines[2], lines[5]]
    assert seen == [{"pct": 2, "detail": "2.00MB of 100.00MB at 2.00MB/s"}]
    assert logparse._download_progress(str(tmp_path)) is None     # gone once the file is done
