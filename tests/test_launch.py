"""--lan sign-in and its QR code."""

import pytest
from fastapi.testclient import TestClient

from leadertape import paths
from leadertape.server import launch
from leadertape.server.app import LAN_COOKIE, create_app


@pytest.fixture
def lan_app(tmp_path):
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     token="T", lan_key="TEST-key")
    yield app
    app.state.jobs.stop()


def test_lan_needs_the_key(lan_app):
    phone = TestClient(lan_app, client=("192.168.1.20", 50000), base_url="http://192.168.1.5:8765")
    assert phone.get("/api/system").status_code == 403
    assert phone.get("/?key=wrong", follow_redirects=False).status_code == 403
    r = phone.get("/?key=TEST-key", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"]
    assert LAN_COOKIE in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    # With the cookie, any Host works (an IP, a .local or Tailscale name) and changes still need the page token.
    phone.cookies.set(LAN_COOKIE, "TEST-key")
    assert phone.get("/api/system").status_code == 200
    assert phone.put("/api/settings", json={"model": "opus"}).status_code == 403
    assert phone.put("/api/settings", json={"model": "opus"}, headers={"x-leadertape-token": "T"}).status_code == 200


def test_lan_keeps_this_mac_as_it_was(lan_app):
    mac = TestClient(lan_app)
    assert mac.get("/api/system").status_code == 200
    assert mac.get("/api/system", headers={"host": "evil.example"}).status_code == 403


def test_without_lan_other_devices_are_refused(tmp_path):
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token="T")
    phone = TestClient(app, client=("192.168.1.20", 50000), base_url="http://192.168.1.5:8765")
    assert phone.get("/?key=anything").status_code == 403
    app.state.jobs.stop()


def test_lan_key_is_kept_and_private():
    key = launch.lan_key()
    assert launch.lan_key() == key and len(key) >= 20
    assert oct(paths.lan_key_file().stat().st_mode & 0o777) == "0o600"


def test_qr_code():
    text = launch.qr_text("http://192.168.1.5:8765/?key=TEST-key")
    assert len(text.splitlines()) > 10 and any(c in text for c in "█▀▄")



def test_the_page_knows_whether_its_on_this_mac(lan_app):
    """The page is told whether it's open on the Mac Leadertape runs on (only there can it show a file in the
    Finder), and the home folder, which it writes paths from."""
    import os
    from pathlib import Path
    from html import escape
    from leadertape.server.webbuild import STATIC
    if os.environ.get("LEADERTAPE_PAGE_PROBLEM") or not (STATIC / "index.html").exists():
        pytest.skip("the page isn't built")
    mac = TestClient(lan_app).get("/").text
    assert '<meta name="leadertape-local" content="1"' in mac
    assert f'<meta name="leadertape-home" content="{escape(str(Path.home()), quote=True)}"' in mac
    phone = TestClient(lan_app, client=("192.168.1.20", 50000), base_url="http://192.168.1.5:8765")
    phone.cookies.set(LAN_COOKIE, "TEST-key")
    assert '<meta name="leadertape-local" content="0"' in phone.get("/").text
