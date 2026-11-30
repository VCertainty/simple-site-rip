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
