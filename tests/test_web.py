"""The web side: main pages load, the licence viewer can't be used to read other files, password sign-in."""
import pytest

from conftest import ssr


@pytest.fixture
def client():
    ssr.app.config["TESTING"] = True
    return ssr.app.test_client()


@pytest.mark.parametrize("path", ["/healthz", "/tasks", "/today", "/quick", "/config", "/api/tasks", "/api/queue"])
def test_pages_load(client, path):
    assert client.get(path).status_code == 200


def test_healthz_reports_version(client):
    assert client.get("/healthz").get_json()["version"] == ssr.APP_VERSION


@pytest.mark.parametrize("name", ["../config/gallery-dl.conf", "..%2Fconfig%2Fgallery-dl.conf", "../app/app.py",
                                  "/etc/passwd", "C:/Windows/win.ini"])
def test_licence_viewer_stays_in_its_folder(client, name):
    r = client.get("/about/licence/" + name, follow_redirects=True)   # "//x" is first redirected by Flask
    assert r.status_code == 404


def test_password_protects_pages_but_not_healthz(client):
    ssr.write_text(ssr.PASSWORD_FILE, ssr.generate_password_hash("secret"))
    try:
        assert client.get("/tasks").status_code == 302          # sent to sign in
        assert client.get("/api/tasks").status_code == 401
        assert client.get("/healthz").status_code == 200
        ssr.app.config["WTF_CSRF_ENABLED"] = False
        assert client.post("/login", data={"password": "wrong"}).status_code == 200   # stays on the form
        client.post("/login", data={"password": "secret"})
        assert client.get("/tasks").status_code == 200
    finally:
        ssr.app.config["WTF_CSRF_ENABLED"] = True
        ssr.os.remove(ssr.PASSWORD_FILE)


def test_login_never_redirects_to_another_site(client):
    ssr.write_text(ssr.PASSWORD_FILE, ssr.generate_password_hash("secret"))
    try:
        ssr.app.config["WTF_CSRF_ENABLED"] = False
        r = client.post("/login", data={"password": "secret", "next": "//evil.example/"})
        assert r.status_code == 302 and "evil.example" not in r.headers["Location"]
    finally:
        ssr.app.config["WTF_CSRF_ENABLED"] = True
        ssr.os.remove(ssr.PASSWORD_FILE)
