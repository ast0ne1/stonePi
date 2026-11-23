"""Pixel World (F19): state.json, kiosk token, settings, surfaces."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import routes, services, world
from stonepi_auth.session import CSRF_COOKIE, PlatformUser

CSRF = "csrf-world"


@pytest.fixture
def tmp_world(monkeypatch, tmp_path):
    monkeypatch.setattr(world, "DATA_DIR", tmp_path)
    world._settings = None
    world._raw_cache = {"at": 0.0, "plots": {}, "summary": "", "updated": None}
    world._prev_fingerprints = {}
    world._success_until = {}
    world._pending_events = {}
    world.clear_mint_flash()
    return tmp_path


@pytest.fixture
def admin_client(monkeypatch, tmp_world):
    admin = PlatformUser(
        user_id="u-admin",
        username="alex",
        display_name="Alex",
        is_admin=True,
        apps=["dashboard", "newscast", "ripple", "radio"],
        session_id="s",
    )
    monkeypatch.setattr(services, "current_user", lambda cookies: admin)
    monkeypatch.setattr(routes, "_alerts_bell", lambda request, user: {"show": False, "dot": False})
    monkeypatch.setattr(routes, "_factory_admin", lambda cookies, user: False)
    monkeypatch.setattr(world, "refresh_cache", lambda force=False: {
        "at": 1.0,
        "summary": "All healthy",
        "updated": "2026-11-22T00:00:00+00:00",
        "plots": {
            "hub": {
                "id": "hub", "name": "StonePi", "accent": "#16191B", "url": "/", "state": "idle",
                "slots": {"devices": [], "jobs": []}, "events": [], "updated": "t", "empty_lot": False,
            },
            "newscast": {
                "id": "newscast", "name": "NewsCast", "accent": "#8b1e1e", "url": "/news/", "state": "idle",
                "slots": {"news_wall": [], "briefing": []}, "events": [], "updated": "t", "empty_lot": False,
            },
        },
    })
    # Avoid Auth/collector side effects when building filtered state.
    monkeypatch.setattr(world, "build_state_for_viewer", lambda **kw: {
        "ok": True,
        "enabled": True,
        "kiosk": kw.get("kiosk", False),
        "reduced_motion": False,
        "summary": "All healthy",
        "updated": "t",
        "plots": [
            {"id": "hub", "state": "idle", "empty_lot": False, "slots": {}},
            {"id": "newscast", "state": "idle", "empty_lot": False, "slots": {}},
            {"id": "radio", "state": "idle", "empty_lot": True, "slots": {}},
        ],
    })
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app, follow_redirects=False)
    client.cookies.set(CSRF_COOKIE, CSRF)
    return client


def test_piece_frame_aliases():
    assert world.piece_frame("paper", "ready") == 1
    assert world.piece_frame("paper", "none") == 0
    assert world.piece_frame("bell", "ringing") == 1
    assert world.piece_frame("lamp", "live") == 1
    assert world.piece_frame("machine", "busy") == 1
    assert world.piece_frame("screen-small", "fault") == 2
    assert world.piece_frame("window-far", "dusk") == 3
    assert world.piece_frame("rack", 4) == 4


def test_token_mint_and_ok(tmp_world):
    token, settings = world.mint_token(user_id="u1", username="jo", apps=["newscast"])
    assert settings["token_hash"]
    assert world.token_ok(token, settings["token_hash"])
    assert not world.token_ok("nope", settings["token_hash"])
    assert world.take_mint_flash() == token
    assert world.take_mint_flash() == ""
    world.mint_token(user_id="u1", username="jo", apps=["newscast"])
    world.revoke_token()
    assert world.load_settings()["token_hash"] == ""
    assert world.take_mint_flash() == ""


def test_settings_public_and_disabled_state(tmp_world):
    world.save_settings({"enabled": False, "reduced_motion": True})
    pub = world.settings_public()
    assert pub["enabled"] is False and pub["reduced_motion"] is True
    payload = world.build_state_for_viewer(allowed_apps={"newscast"}, is_admin=False)
    assert payload["enabled"] is False and payload["plots"] == []


def test_world_page_requires_sign_in(monkeypatch, tmp_world):
    monkeypatch.setattr(services, "current_user", lambda cookies: None)
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app, follow_redirects=False)
    resp = client.get("/world")
    assert resp.status_code == 303


def test_world_page_signed_in(admin_client):
    resp = admin_client.get("/world")
    assert resp.status_code == 200
    assert b"Pixel World" in resp.content
    assert b"data-world-canvas" in resp.content


def test_state_json_session(admin_client):
    resp = admin_client.get("/world/state.json")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["kiosk"] is False
    assert any(p["id"] == "hub" for p in body["plots"])


def test_kiosk_token_accept_and_reject(admin_client, tmp_world, monkeypatch):
    token, _ = world.mint_token(user_id="u-admin", username="alex", apps=["newscast", "radio"])
    world.take_mint_flash()  # consume so Settings tests stay isolated
    monkeypatch.setattr(world, "kiosk_allowed_apps", lambda uid: {"newscast", "radio"})
    bad = admin_client.get("/world/state.json", params={"display": "bad-token"})
    assert bad.status_code == 403
    ok = admin_client.get("/world/state.json", params={"display": token})
    assert ok.status_code == 200
    assert ok.json()["kiosk"] is True
    page = admin_client.get("/world", params={"display": token})
    assert page.status_code == 200
    assert b"world-kiosk" in page.content
    # Secure flag follows request scheme (TestClient is http → no Secure).
    set_cookie = page.headers.get("set-cookie") or ""
    assert "sp_world=" in set_cookie
    assert "HttpOnly" in set_cookie


def test_kiosk_blocked_when_homepage_surface_off(admin_client, tmp_world, monkeypatch):
    token, _ = world.mint_token(user_id="u-admin", username="alex", apps=["newscast"])
    world.take_mint_flash()
    world.save_settings({"surfaces": {"homepage": False, "carthing": False}})
    monkeypatch.setattr(world, "kiosk_allowed_apps", lambda uid: {"newscast"})
    page = admin_client.get("/world", params={"display": token})
    assert page.status_code == 403
    state = admin_client.get("/world/state.json", params={"display": token})
    assert state.status_code == 403
    # Signed-in Dashboard /world still works when Homepage is off.
    signed = admin_client.get("/world")
    assert signed.status_code == 200


def test_normalize_embed_origins():
    assert world.normalize_embed_origins("http://192.168.1.50:3000/\nhttps://home.local") == [
        "http://192.168.1.50:3000",
        "https://home.local",
    ]
    # A pasted page address keeps only its origin (all the browser compares).
    assert world.normalize_embed_origins("http://192.168.1.50:3000/#world") == ["http://192.168.1.50:3000"]
    assert world.normalize_embed_origins("http://host.lan/path?q=1") == ["http://host.lan"]
    assert world.normalize_embed_origins("ftp://192.168.0.1") == []
    assert world.parse_embed_origins("192.168.1.50:3000\nhttp://ok.lan") == (["http://ok.lan"], ["192.168.1.50:3000"])
    assert world.parse_embed_origins("http://bad host") == (["http://bad"], ["host"])  # split on spaces
    assert world.parse_embed_origins("http://x.lan:99999") == ([], ["http://x.lan:99999"])


def test_live_embed_origins_reads_the_helper_snippet(tmp_path):
    conf = tmp_path / "stonepi-world-embed.conf"
    assert world.live_embed_origins(conf) is None  # missing (run-dev)
    conf.write_text(
        "# cross-origin iframe; CSP frame-ancestors is the allowlist.\n"
        "location ^~ /world {\n"
        "    add_header Content-Security-Policy \"default-src 'self'; frame-ancestors 'self' "
        "http://192.168.1.50:3000 https://home.lan:8443; form-action 'self'\" always;\n}\n",
        encoding="utf-8",
    )
    assert world.live_embed_origins(conf) == ["http://192.168.1.50:3000", "https://home.lan:8443"]
    conf.write_text(
        "location ^~ /world {\n    add_header Content-Security-Policy \"frame-ancestors 'self'; x\" always;\n}\n",
        encoding="utf-8",
    )
    assert world.live_embed_origins(conf) == []


def test_settings_world_save_fixes_drift_and_refuses_bad_lines(admin_client, tmp_world, monkeypatch):
    calls = []
    monkeypatch.setattr(world, "apply_embed_origins", lambda origins=None: calls.append(list(origins or [])) or (True, "ok"))
    form = {"csrf_token": CSRF, "action": "save", "enabled": "1", "surface_homepage": "1"}
    world.save_settings({"embed_origins": ["http://192.168.1.50:3000"]})

    # Settings already hold the origin but nginx serves 'self' only: Save must re-apply.
    monkeypatch.setattr(world, "live_embed_origins", lambda path=None: [])
    resp = admin_client.post("/settings/world", data={**form, "embed_origins": "http://192.168.1.50:3000"})
    assert resp.status_code == 303 and "err=" not in resp.headers["location"]
    assert calls == [["http://192.168.1.50:3000"]]

    # In sync: no helper call.
    calls.clear()
    monkeypatch.setattr(world, "live_embed_origins", lambda path=None: ["http://192.168.1.50:3000"])
    admin_client.post("/settings/world", data={**form, "embed_origins": "http://192.168.1.50:3000/#world"})
    assert calls == []

    # A line that is not an address is refused, nothing saved, nginx untouched.
    resp = admin_client.post("/settings/world", data={**form, "embed_origins": "192.168.1.50:3000"})
    assert "err=" in resp.headers["location"] and "Not+a+web+address" in resp.headers["location"].replace("%20", "+")
    assert calls == []
    assert world.load_settings()["embed_origins"] == ["http://192.168.1.50:3000"]


def test_settings_world_save_and_mint(admin_client, tmp_world, monkeypatch):
    calls = []

    def _apply(origins=None):
        calls.append(list(origins or []))
        return True, "ok"

    monkeypatch.setattr(world, "apply_embed_origins", _apply)
    resp = admin_client.post(
        "/settings/world",
        data={
            "csrf_token": CSRF,
            "action": "save",
            "enabled": "1",
            "reduced_motion": "1",
            "surface_homepage": "1",
            "surface_carthing": "1",
            "embed_origins": "http://192.168.1.50:3000\nhttp://192.168.1.50:3000/#world",
        },
    )
    assert resp.status_code == 303 and "tab=world" in resp.headers["location"]
    assert "token=" not in resp.headers["location"]
    saved = world.load_settings()
    assert saved["reduced_motion"] is True
    assert saved["surfaces"]["carthing"] is True
    assert saved["embed_origins"] == ["http://192.168.1.50:3000"]
    assert calls == [["http://192.168.1.50:3000"]]

    # Toggling Car Thing alone must not rewrite nginx.
    calls.clear()
    again = admin_client.post(
        "/settings/world",
        data={
            "csrf_token": CSRF,
            "action": "save",
            "enabled": "1",
            "surface_homepage": "1",
            "embed_origins": "http://192.168.1.50:3000",
        },
    )
    assert again.status_code == 303
    assert world.load_settings()["surfaces"]["carthing"] is False
    assert calls == []

    mint = admin_client.post("/settings/world", data={"csrf_token": CSRF, "action": "mint"})
    assert mint.status_code == 303
    loc = mint.headers["location"]
    assert "tab=world" in loc and "token=" not in loc
    assert world.load_settings()["token_hash"]

    # One-shot flash is what Settings reads (not the query string).
    flashed = world.take_mint_flash()
    assert flashed and world.token_ok(flashed, world.load_settings()["token_hash"])
