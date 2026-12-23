"""Own ntfy server: sign-in header, the connection check, and named stonepi- topics."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

import stonepi_notify
from stonepi_notify import ntfy


@pytest.fixture(autouse=True)
def configured(tmp_path: Path):
    stonepi_notify.configure(
        data_dir=tmp_path,
        vault_token_fn=lambda: "tk_saved",
        vault_password_fn=lambda: "saved-pw",
    )


def test_defaults_and_normalising():
    cfg = stonepi_notify.load_destinations()["ntfy"]
    assert cfg["auth"] == "token" and cfg["username"] == ""
    stonepi_notify.save_destinations({"ntfy": {"auth": "bogus", "username": "  me  "}})
    cfg = stonepi_notify.load_destinations()["ntfy"]
    assert cfg["auth"] == "token" and cfg["username"] == "me"


def test_auth_header_token_and_password():
    assert ntfy.auth_header({"auth": "token"}) == "Bearer tk_saved"
    assert ntfy.auth_header({"auth": "token"}, token="tk_new") == "Bearer tk_new"
    basic = ntfy.auth_header({"auth": "password", "username": "stonepi"})
    assert basic == "Basic " + base64.b64encode(b"stonepi:saved-pw").decode()
    assert ntfy.auth_header({"auth": "password", "username": ""}) is None
    assert ntfy.auth_header({"auth": "password"}, username="u", password="p") == "Basic " + base64.b64encode(b"u:p").decode()


def test_publish_sends_basic_auth(monkeypatch):
    seen = {}

    def fake_post(server, topic, body, headers):
        seen.update(server=server, topic=topic, headers=headers)
        return {"ok": True, "message": "Sent.", "status": 200}

    monkeypatch.setattr(ntfy, "_post", fake_post)
    cfg = {"enabled": True, "server": "https://ntfy.home.example/", "auth": "password", "username": "stonepi"}
    assert ntfy.publish_ntfy(topic="stonepi-alice", title="t", body="b", cfg=cfg)["ok"]
    assert seen["server"] == "https://ntfy.home.example" and seen["topic"] == "stonepi-alice"
    assert seen["headers"]["Authorization"].startswith("Basic ")


@pytest.mark.parametrize(
    ("status", "words"),
    [(401, "refused StonePi's sign-in"), (403, "write access to stonepi-*"), (None, "Couldn't reach")],
)
def test_check_explains_failures(monkeypatch, status, words):
    seen = {}

    def fake_post(server, topic, body, headers):
        seen.update(topic=topic, headers=headers)
        return {"ok": False, "message": "boom", "status": status}

    monkeypatch.setattr(ntfy, "_post", fake_post)
    result = stonepi_notify.check_ntfy("https://ntfy.home.example", auth="password", username="u", password="p")
    assert not result["ok"] and words in result["message"]
    assert "signed in, but" not in result["message"]
    assert seen["topic"] == stonepi_notify.CHECK_TOPIC
    assert seen["headers"]["Cache"] == "no" and seen["headers"]["Priority"] == "1"


def test_check_needs_a_scheme():
    assert "https://" in stonepi_notify.check_ntfy("ntfy.home.example")["message"]


def test_clean_topic():
    assert stonepi_notify.clean_topic("alice") == ("stonepi-alice", "")
    assert stonepi_notify.clean_topic(" stonepi-alice_2 ") == ("stonepi-alice_2", "")
    for bad in ("", "stonepi-", "a b", "a/b", "ä", "x" * 57):
        assert stonepi_notify.clean_topic(bad)[0] is None, bad


def test_suggest_topic_skips_taken_names():
    assert stonepi_notify.suggest_topic("Alice B.") == "stonepi-aliceb"
    stonepi_notify.save_subscription("u1", {"topic": "stonepi-alice"})
    assert stonepi_notify.suggest_topic("alice", user_id="u2") == "stonepi-alice-2"
    assert stonepi_notify.suggest_topic("alice", user_id="u1") == "stonepi-alice"
    assert stonepi_notify.suggest_topic("") == "stonepi-me"


def test_topic_ready_follows_the_server():
    legacy = {"topic": "stonepi-x-abc", "server": ""}
    assert stonepi_notify.topic_ready(legacy, "https://ntfy.sh")
    assert not stonepi_notify.topic_ready(legacy, "https://ntfy.home.example")
    named = {"topic": "stonepi-alice", "server": "https://ntfy.home.example"}
    assert stonepi_notify.topic_ready(named, "https://ntfy.home.example/")
    assert not stonepi_notify.topic_ready({"topic": ""}, "https://ntfy.sh")


def test_a_redirect_that_drops_the_message_is_a_failure():
    """http:// that 301s to https:// turns the POST into a GET: 200 from the web page, nothing sent."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        code = 301
        posts = 0

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path.startswith("/new/"):
                Handler.posts += 1
                self.send_response(200)
            else:
                self.send_response(Handler.code)
                self.send_header("Location", "/new" + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        server = f"http://127.0.0.1:{httpd.server_port}"
        result = stonepi_notify.check_ntfy(server)
        assert not result["ok"] and "redirects to" in result["message"]
        Handler.code = 308  # keeps the POST: still fine
        assert stonepi_notify.check_ntfy(server)["ok"] and Handler.posts == 1
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_sign_in_only_goes_to_its_own_server():
    cfg = {"auth": "password", "username": "me", "server": "https://ntfy.sh", "signin_server": "https://ntfy.home.example"}
    assert ntfy.auth_header(cfg) is None
    assert ntfy.auth_header({**cfg, "server": "https://ntfy.home.example/"}).startswith("Basic ")
    assert ntfy.auth_header({**cfg, "signin_server": ""}).startswith("Basic ")  # saved before this was kept
