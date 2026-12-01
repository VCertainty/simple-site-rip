"""The per-site limit: only N tasks for the same site run at once; other sites aren't held up."""
import threading

from ssr import common, engine


def test_site_of_a_task_is_its_first_links_host(tmp_path):
    common.write_text(str(tmp_path / "urls.txt"), "# note\nhttps://www.Example.com/a\nhttps://other.org/b\n")
    assert engine._task_site(str(tmp_path)) == "example.com"


def test_third_task_for_a_site_waits_but_other_sites_start(monkeypatch):
    monkeypatch.setattr(engine, "_task_max_concurrent", 10)
    monkeypatch.setattr(engine, "_task_site_max", 2)
    monkeypatch.setattr(engine, "_site_running", {})
    monkeypatch.setattr(engine, "_tasks_running", 0)
    monkeypatch.setattr(engine, "_tasks_queued", 0)
    engine._acquire_slot("a.com")
    engine._acquire_slot("a.com")
    started = threading.Event()

    def third():
        """A third a.com task: must wait for a free a.com slot."""
        engine._acquire_slot("a.com")
        started.set()

    t = threading.Thread(target=third, daemon=True)
    t.start()
    assert not started.wait(0.3)                     # held back by the per-site limit
    engine._acquire_slot("b.com")                    # a different site starts straight away
    engine._release_slot("a.com")
    assert started.wait(2)                           # a slot for a.com came free
    for site in ("a.com", "a.com", "b.com"):
        engine._release_slot(site)
    assert engine._tasks_running == 0 and engine._site_running == {"a.com": 0, "b.com": 0}
