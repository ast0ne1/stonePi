"""U46 LAN gate, U47 page shares, U48 access helpers."""

from __future__ import annotations

import pytest

from app.services import access, settings
from stonepi_auth.csrf import CSRF_COOKIE
from stonepi_auth.session import COOKIE_NAME

from tests.test_permissions import (
    JSON,
    SECRET,
    _add,
    _as_admin,
    _as_kim,
    _as_sam,
    _basic,
    _make_client,
    _page_id,
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    import stonepi_contracts

    monkeypatch.setattr(stonepi_contracts, "emit_event", lambda ev: True)
    return _make_client(tmp_path, monkeypatch, secret=SECRET)


def test_ip_is_lan_matches_pebble_geo():
    assert access.ip_is_lan("192.168.0.10")
    assert access.ip_is_lan("10.0.0.2")
    assert access.ip_is_lan("127.0.0.1")
    assert not access.ip_is_lan("100.64.1.2")
    assert not access.ip_is_lan("8.8.8.8")


def test_parse_client_ip_uses_xff_when_peer_is_loopback():
    class _Req:
        def __init__(self, headers, remote_addr="127.0.0.1"):
            self.headers = headers
            self.remote_addr = remote_addr

    # Direct hit: ignore spoofed XFF.
    assert access.parse_client_ip(_Req({"X-Forwarded-For": "8.8.8.8"}, remote_addr="192.168.0.10")) == "192.168.0.10"
    # Proxy / Tailscale Serve: loopback peer + XFF client.
    assert (
        access.parse_client_ip(
            _Req({"X-Real-IP": "127.0.0.1", "X-Forwarded-For": "100.64.1.2, 127.0.0.1"})
        )
        == "100.64.1.2"
    )


def test_upload_max_mb_clamped():
    assert settings.normalize_upload_max_mb("100") == 100
    assert settings.normalize_upload_max_mb("5") == settings.UPLOAD_MAX_MB_MIN
    assert settings.normalize_upload_max_mb("9999") == settings.UPLOAD_MAX_MB_CEILING
    assert settings.normalize_upload_max_mb("nope") == settings.UPLOAD_MAX_MB_DEFAULT


def test_site_zip_unpack_follows_upload_ceiling():
    from io import BytesIO
    import zipfile

    from app.services import pages as pages_svc

    assert pages_svc.MAX_ZIP_UNCOMPRESSED == settings.UPLOAD_MAX_MB_CEILING * 1024 * 1024
    small = BytesIO()
    with zipfile.ZipFile(small, "w") as zf:
        zf.writestr("index.html", "<html>ok</html>")
    assert "index.html" in pages_svc.extract_site_zip(small.getvalue(), max_uncompressed=1024 * 1024)
    fat = BytesIO()
    with zipfile.ZipFile(fat, "w") as zf:
        zf.writestr("index.html", "x" * 5000)
    try:
        pages_svc.extract_site_zip(fat.getvalue(), max_uncompressed=1000)
        raise AssertionError("expected zip too large")
    except ValueError as exc:
        assert "too large" in str(exc).lower()


def test_settings_upload_max_mb_updates_flask(client):
    from stonepi_auth.csrf import CSRF_COOKIE

    _as_admin(client)
    client.set_cookie(CSRF_COOKIE, "csrf")
    resp = client.post(
        "/admin/settings",
        data={
            "csrf_token": "csrf",
            "settings_tab": "device",
            "remote_access": "1",
            "upload_max_mb": "200",
            "instance_name": "Home",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (200, 302, 303)
    with client.application.app_context():
        from app.db import SessionLocal

        db = SessionLocal()
        try:
            assert settings.upload_max_mb(db) == 200
        finally:
            db.close()
    # before_request / save both refresh the Flask cap
    assert client.application.config["MAX_CONTENT_LENGTH"] == 200 * 1024 * 1024
    page = client.get("/admin/settings?tab=device")
    assert page.status_code == 200
    assert b'name="upload_max_mb"' in page.data
    assert b'value="200"' in page.data


def _settings_snapshot(client):
    from app.db import SessionLocal

    with client.application.app_context():
        db = SessionLocal()
        try:
            return (
                settings.upload_max_mb(db),
                settings.remote_access_allowed(db),
                settings.get_value(db, "instance_name"),
            )
        finally:
            db.close()


def _save_device(client, **fields):
    _as_admin(client)
    client.set_cookie(CSRF_COOKIE, "csrf")
    data = {"csrf_token": "csrf", "settings_tab": "device", "remote_access": "1", "upload_max_mb": "100"}
    data.update(fields)
    return client.post("/admin/settings", data=data, headers=JSON)


def test_device_save_skips_upload_helper_when_limit_unchanged(client, monkeypatch):
    from app.services import upload_limit

    calls = []
    monkeypatch.setattr(upload_limit, "apply_upload_max_mb", lambda mb: calls.append(mb) or (True, "ok"))
    assert _save_device(client, upload_max_mb="100", instance_name="Home").status_code == 200
    assert calls == []  # default is already 100: no helper, no nginx reload
    assert _save_device(client, upload_max_mb="250").status_code == 200
    assert calls == [250]
    assert _save_device(client, upload_max_mb="250", instance_name="Other").status_code == 200
    assert calls == [250]


def test_device_save_failed_upload_helper_saves_nothing(client, monkeypatch):
    from app.services import upload_limit

    before = _settings_snapshot(client)
    monkeypatch.setattr(upload_limit, "apply_upload_max_mb", lambda mb: (False, "nginx said no"))
    resp = _save_device(client, upload_max_mb="300", remote_access="", instance_name="Changed")
    assert resp.status_code == 400
    assert "nginx said no" in resp.get_json()["message"]
    assert _settings_snapshot(client) == before  # remote access and name untouched too


def test_device_save_wrong_password_saves_nothing(client, monkeypatch):
    from app.services import upload_limit

    calls = []
    monkeypatch.setattr(upload_limit, "apply_upload_max_mb", lambda mb: calls.append(mb) or (True, "ok"))
    before = _settings_snapshot(client)
    resp = _save_device(
        client,
        upload_max_mb="300",
        instance_name="Changed",
        current_password="definitely-wrong",
        new_password="newpass1",
        new_password_confirm="newpass1",
    )
    assert resp.status_code == 400
    assert calls == []
    assert _settings_snapshot(client) == before


def test_remote_access_off_blocks_non_lan(client, monkeypatch):
    _as_admin(client)
    # Force the setting through an app context / db open.
    with client.application.app_context():
        from app.db import SessionLocal, init_db

        if SessionLocal is None:
            init_db()
        db = SessionLocal()
        try:
            settings.set_remote_access(db, False)
        finally:
            db.close()

    monkeypatch.setattr(access, "parse_client_ip", lambda request: "8.8.8.8")
    blocked = client.get("/healthz")
    # healthz is exempt
    assert blocked.status_code == 200
    denied = client.get("/admin")
    assert denied.status_code == 403
    assert b"home network" in denied.data

    monkeypatch.setattr(access, "parse_client_ip", lambda request: "192.168.0.50")
    ok = client.get("/admin")
    assert ok.status_code == 200


def test_share_lets_recipient_open_without_page_password(client):
    _as_sam(client)
    assert _add(client, "party", protect=True).status_code == 200
    page_id = _page_id(client, "party")
    assert page_id

    # Kim without share is challenged.
    _as_kim(client)
    challenged = client.get("/u/sam/party")
    assert challenged.status_code in (302, 303, 401)

    # Ensure Kim's local FileServe user exists, then Sam shares with them.
    kim_id = _kim_local_id(client)
    _as_sam(client)
    client.set_cookie(CSRF_COOKIE, "csrf")
    shared = client.post(
        f"/admin/share/{page_id}",
        data={"csrf_token": "csrf", "user_id": str(kim_id)},
        headers=JSON,
        follow_redirects=False,
    )
    assert shared.status_code in (200, 302, 303)

    _as_kim(client)
    assert client.get("/u/sam/party").status_code == 200
    listed = client.get("/admin").get_data(as_text=True)
    assert "Shared with me" in listed
    assert "party" in listed.lower() or "Party" in listed


def test_share_recipient_cannot_open_disabled_page(client):
    # Sam may only host protected pages by default; protect then turn Off.
    _as_sam(client)
    assert _add(client, "quiet", protect=True).status_code == 200
    page_id = _page_id(client, "quiet")
    kim_id = _kim_local_id(client)
    _as_sam(client)
    client.set_cookie(CSRF_COOKIE, "csrf")
    assert client.post(
        f"/admin/share/{page_id}",
        data={"csrf_token": "csrf", "user_id": str(kim_id)},
        headers=JSON,
        follow_redirects=False,
    ).status_code in (200, 302, 303)
    assert client.post(
        f"/admin/toggle/{page_id}",
        data={"csrf_token": "csrf"},
        headers=JSON,
        follow_redirects=False,
    ).status_code in (200, 302, 303)
    _as_kim(client)
    assert client.get("/u/sam/quiet").status_code == 404
    # Owner can still preview an Off page.
    _as_sam(client)
    assert client.get("/u/sam/quiet").status_code == 200


def _kim_local_id(client) -> int:
    """FileServe local user id for platform kim (created on first sign-in)."""
    _as_kim(client)
    client.get("/admin")
    with client.application.app_context():
        from app.db import SessionLocal
        from app.models import User

        db = SessionLocal()
        try:
            row = db.query(User).filter(User.username == "kim").one()
            return int(row.id)
        finally:
            db.close()


def test_branded_login_opens_page(client):
    _as_admin(client)
    client.set_cookie(CSRF_COOKIE, "csrf")
    assert _add(client, "kit", protect=True).status_code == 200
    client.delete_cookie(COOKIE_NAME)
    gate = client.get("/kit")
    assert gate.status_code in (302, 303)
    loc = gate.headers.get("Location", "")
    assert "/page-login" in loc
    form = client.get(loc)
    assert form.status_code == 200
    assert b"Open" in form.data
    # Wrong password stays on the form.
    bad = client.post(
        "/page-login",
        data={"csrf_token": "csrf", "page_id": "1", "next": "/kit", "username": "guest", "password": "nope"},
        follow_redirects=False,
    )
    assert bad.status_code == 200
    assert b"Wrong" in bad.data
    good = client.post(
        "/page-login",
        data={"csrf_token": "csrf", "page_id": "1", "next": "/kit", "username": "guest", "password": "secret1"},
        follow_redirects=False,
    )
    assert good.status_code in (302, 303)
    assert client.get("/kit").status_code == 200
    # Basic still works for non-browser clients.
    client.delete_cookie("session")
    assert client.get("/kit", headers=_basic("guest", "secret1")).status_code == 200
