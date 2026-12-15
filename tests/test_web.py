"""The web side: main pages load, the licence viewer can't be used to read other files, password sign-in."""
import os
import pytest

from werkzeug.security import generate_password_hash

from ssr import common, web


@pytest.fixture
def client():
    web.app.config["TESTING"] = True
    return web.app.test_client()


@pytest.mark.parametrize("path", ["/healthz", "/tasks", "/today", "/quick", "/config", "/api/tasks", "/api/queue"])
def test_pages_load(client, path):
    assert client.get(path).status_code == 200


def test_healthz_reports_version(client):
    assert client.get("/healthz").get_json()["version"] == common.APP_VERSION


@pytest.mark.parametrize("name", ["../config/gallery-dl.conf", "..%2Fconfig%2Fgallery-dl.conf", "../app/app.py",
                                  "/etc/passwd", "C:/Windows/win.ini"])
def test_licence_viewer_stays_in_its_folder(client, name):
    r = client.get("/about/licence/" + name, follow_redirects=True)   # "//x" is first redirected by Flask
    assert r.status_code == 404


def test_password_protects_pages_but_not_healthz(client):
    common.write_text(web.PASSWORD_FILE, generate_password_hash("secret"))
    try:
        assert client.get("/tasks").status_code == 302          # sent to sign in
        assert client.get("/api/tasks").status_code == 401
        assert client.get("/healthz").status_code == 200
        web.app.config["WTF_CSRF_ENABLED"] = False
        assert client.post("/login", data={"password": "wrong"}).status_code == 200   # stays on the form
        client.post("/login", data={"password": "secret"})
        assert client.get("/tasks").status_code == 200
    finally:
        web.app.config["WTF_CSRF_ENABLED"] = True
        os.remove(web.PASSWORD_FILE)


@pytest.mark.parametrize("pkg, expected", [("yt-dlp", ["yt-dlp", "yt-dlp-ejs"]), ("gallery-dl", ["gallery-dl"])])
def test_tool_update_keeps_youtube_solver_in_step(client, monkeypatch, pkg, expected):
    """Updating yt-dlp also updates yt-dlp-ejs: a new yt-dlp rejects an older solver and loses YouTube formats."""
    from ssr import routes_config
    calls = []
    monkeypatch.setattr(routes_config.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or type("R", (), {"returncode": 0})())
    web.app.config["WTF_CSRF_ENABLED"] = False
    try:
        assert client.post("/api/tools/update", json={"package": pkg}).status_code == 200
    finally:
        web.app.config["WTF_CSRF_ENABLED"] = True
    assert calls[0][-len(expected):] == expected and calls[0][-len(expected) - 1] == "-q"


def test_login_never_redirects_to_another_site(client):
    common.write_text(web.PASSWORD_FILE, generate_password_hash("secret"))
    try:
        web.app.config["WTF_CSRF_ENABLED"] = False
        r = client.post("/login", data={"password": "secret", "next": "//evil.example/"})
        assert r.status_code == 302 and "evil.example" not in r.headers["Location"]
    finally:
        web.app.config["WTF_CSRF_ENABLED"] = True
        os.remove(web.PASSWORD_FILE)
