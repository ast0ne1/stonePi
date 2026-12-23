"""Notify: admin-only guard, event approvals form, and the /api/me personal alerts API."""

from __future__ import annotations

import os
import tempfile
import uuid

import pytest

_DATA = tempfile.mkdtemp(prefix="notify-test-")
SECRET = "test-session-secret"
os.environ["STONEPI_SESSION_SECRET"] = SECRET
os.environ["STONEPI_DATA_DIR"] = _DATA
os.environ["STONEPI_EMIT_RETRY_PATH"] = os.path.join(_DATA, "emit-retry.jsonl")

from fastapi.testclient import TestClient  # noqa: E402

import stonepi_notify  # noqa: E402
from stonepi_auth.session import COOKIE_NAME, CSRF_COOKIE, encode_session  # noqa: E402

from app import me_routes, people  # noqa: E402
from app.main import app  # noqa: E402

ADMIN = str(uuid.uuid4())
ALICE = str(uuid.uuid4())
BOB = str(uuid.uuid4())
CSRF = "csrf-token-123"


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    roster = {
        ADMIN: {"is_admin": True, "phone_alerts": True},
        ALICE: {"is_admin": False, "phone_alerts": True},
        BOB: {"is_admin": False, "phone_alerts": False},
    }
    stonepi_notify.configure(data_dir=tmp_path, people_fn=lambda: roster)
    monkeypatch.setattr(me_routes, "load_people", lambda: roster)
    monkeypatch.setattr(people, "load_people", lambda **_: roster)
    stonepi_notify.save_destinations({"ntfy": {"enabled": True, "server": "https://ntfy.sh"}})
    sent: list[dict] = []

    def fake_deliver(**kwargs):
        sent.append(kwargs)
        return {"ok": True, "message": "Sent."}

    monkeypatch.setattr(stonepi_notify, "deliver_ntfy", fake_deliver)
    household = [
        {"id": ADMIN, "display_name": "Alex", "is_admin": True, "phone_alerts": True, "enabled": True},
        {"id": ALICE, "display_name": "Alice", "is_admin": False, "phone_alerts": True, "enabled": True},
        {"id": BOB, "display_name": "Bob", "is_admin": False, "phone_alerts": False, "enabled": True},
    ]
    toggles: list[tuple] = []
    monkeypatch.setattr(people, "auth_users", lambda cookies: [dict(u) for u in household])
    monkeypatch.setattr(people, "set_phone_alerts", lambda cookies, uid, on: toggles.append((uid, on)) or (True, "Saved."))
    yield {"roster": roster, "sent": sent, "household": household, "toggles": toggles}


def client_for(uid: str | None, *, is_admin: bool = False, username: str = "person") -> TestClient:
    client = TestClient(app, base_url="http://testserver")
    client.cookies.set(CSRF_COOKIE, CSRF)
    if uid:
        client.cookies.set(
            COOKIE_NAME,
            encode_session(
                secret=SECRET,
                user_id=uid,
                username=username,
                display_name=username,
                is_admin=is_admin,
                apps=["notify", "newscast"],
                session_id="sid",
            ),
        )
    return client


def admin() -> TestClient:
    return client_for(ADMIN, is_admin=True, username="alex")


def alice() -> TestClient:
    return client_for(ALICE, username="alice")


H = {"X-StonePi-CSRF": CSRF}


# -- admin-only Notify ---------------------------------------------------------


def test_non_admin_denied_notify_pages():
    for path in ("/alerts", "/history", "/displays"):
        response = alice().get(path, follow_redirects=False)
        assert response.status_code == 403, path
        assert "administrators" in response.text


def test_admin_sees_approvals_with_needs_review():
    response = admin().get("/alerts")
    assert response.status_code == 200
    assert "Choose alerts" in response.text
    assert "Needs review" in response.text
    assert "Paper sent to reader" in response.text


def test_prefs_form_saves_approvals_and_passes_csrf():
    form = {
        "csrf_token": CSRF,
        "event_known_system.disk_warning": "1",
        "approve_system.disk_warning": "1",
        "urgent_system.disk_warning": "1",
        "event_known_studio.site_published": "1",
    }
    response = admin().post("/alerts/approvals", data=form, follow_redirects=False)
    assert response.status_code == 303
    assert "err=" not in response.headers["location"]
    events = stonepi_notify.load_prefs()["events"]
    assert events["system.disk_warning"] == {"approved": True, "admin_only": False, "urgent": True}
    assert events["studio.site_published"]["approved"] is False


def test_advanced_form_sets_household_channel():
    form = {"csrf_token": CSRF, "server": "https://ntfy.sh", "household_topic": "kitchen-abc", "action": "save"}
    response = admin().post("/alerts/connection", data=form, follow_redirects=False)
    assert "err=" not in response.headers["location"]
    assert stonepi_notify.load_destinations()["ntfy"]["household_topic"] == "kitchen-abc"


# -- /api/me -------------------------------------------------------------------


def test_me_requires_sign_in():
    assert client_for(None).get("/api/me/subscription").status_code == 401


def test_me_disabled_user_is_signed_out(fresh):
    fresh["roster"].pop(ALICE)
    assert alice().get("/api/me/subscription").status_code == 401


def test_me_not_allowed_without_phone_alerts():
    bob = client_for(BOB, username="bob")
    body = bob.get("/api/me/subscription").json()
    assert body["allowed"] is False
    assert body["subscription"] is None
    assert bob.put("/api/me/subscription", json={"enabled": True}, headers=H).status_code == 403


def test_me_offers_only_approved_events():
    stonepi_notify.save_prefs(
        {"events": {"pricewatch.price_drop": True, "system.disk_warning": True, "studio.site_published": False}}
    )
    ids = {e["id"] for g in alice().get("/api/me/subscription").json()["groups"] for e in g["events"]}
    assert ids == {"pricewatch.price_drop"}  # disk warning is admin-only; studio not approved
    admin_ids = {e["id"] for g in admin().get("/api/me/subscription").json()["groups"] for e in g["events"]}
    assert admin_ids == {"pricewatch.price_drop", "system.disk_warning"}


def test_me_turn_on_choose_quiet_hours_and_off():
    stonepi_notify.save_prefs({"events": {"pricewatch.price_drop": True}})
    client = alice()
    assert client.get("/api/me/subscription").json()["needs_setup"] is True

    on = client.put("/api/me/subscription", json={"enabled": True}, headers=H).json()
    topic = on["subscription"]["topic"]
    assert topic.startswith("stonepi-alice-")
    assert on["subscribe"]["web_url"] == f"https://ntfy.sh/{topic}"
    assert on["subscribe"]["app_url"] == f"ntfy://ntfy.sh/{topic}"
    assert on["needs_setup"] is False

    body = client.put(
        "/api/me/subscription",
        json={
            "events": {"pricewatch.price_drop": True, "system.disk_warning": True},
            "quiet_hours": {"enabled": True, "start": "22:30", "end": "06:45"},
        },
        headers=H,
    ).json()
    sub = stonepi_notify.get_subscription(ALICE)
    assert sub["events"] == {"pricewatch.price_drop": True}  # not-offered tick ignored
    assert sub["quiet_hours"] == {"enabled": True, "start": "22:30", "end": "06:45"}
    assert body["groups"][0]["events"][0]["ticked"] is True

    off = client.put("/api/me/subscription", json={"enabled": False}, headers=H).json()
    assert off["subscription"]["enabled"] is False
    assert off["subscription"]["topic"] == topic
    assert off["needs_setup"] is False  # set up before: no "not set up" nudge after turning off


def test_me_keeps_ticks_for_temporarily_unapproved_events():
    stonepi_notify.save_prefs({"events": {"pricewatch.price_drop": True, "studio.site_published": True}})
    client = alice()
    client.put("/api/me/subscription", json={"enabled": True, "events": {"studio.site_published": True}}, headers=H)
    stonepi_notify.save_prefs({"events": {"pricewatch.price_drop": True, "studio.site_published": False}})
    client.put("/api/me/subscription", json={"events": {"pricewatch.price_drop": True}}, headers=H)
    assert stonepi_notify.get_subscription(ALICE)["events"] == {
        "studio.site_published": True,
        "pricewatch.price_drop": True,
    }


def test_me_writes_need_csrf():
    client = alice()
    assert client.put("/api/me/subscription", json={"enabled": True}).status_code == 403
    assert client.post("/api/me/test").status_code == 403
    assert client.post("/api/me/rotate").status_code == 403


def test_me_cannot_enable_when_household_alerts_off():
    stonepi_notify.save_destinations({"ntfy": {"enabled": False}})
    client = alice()
    assert client.get("/api/me/subscription").json()["available"] is False
    assert client.put("/api/me/subscription", json={"enabled": True}, headers=H).status_code == 409


def test_me_test_goes_to_own_topic(fresh):
    client = alice()
    assert client.post("/api/me/test", headers=H).status_code == 409
    topic = client.put("/api/me/subscription", json={"enabled": True}, headers=H).json()["subscription"]["topic"]
    assert client.post("/api/me/test", headers=H).json()["ok"] is True
    assert fresh["sent"][-1]["topic"] == topic
    assert fresh["sent"][-1]["user"] == ALICE


def test_me_test_shows_in_your_recent_notifications(fresh, monkeypatch):
    """A personal test is recorded as delivered to you, so the Dashboard bell lists it."""
    from stonepi_notify import ntfy as ntfy_mod

    monkeypatch.setattr(stonepi_notify, "deliver_ntfy", ntfy_mod.deliver_ntfy)
    monkeypatch.setattr(ntfy_mod, "publish_ntfy", lambda **kw: {"ok": True, "message": "Sent."})
    client = alice()
    client.put("/api/me/subscription", json={"enabled": True}, headers=H)
    assert client.post("/api/me/test", headers=H).json()["ok"] is True
    recent = client.get("/api/me/apps/dashboard").json()["recent"]
    assert recent and recent[0]["title"] == "StonePi" and recent[0]["app_label"] == "Notify" and recent[0]["ok"]
    assert client_for(BOB, username="bob").get("/api/me/apps/dashboard").json()["recent"] == []


def test_me_rotate_changes_topic():
    client = alice()
    first = client.put("/api/me/subscription", json={"enabled": True}, headers=H).json()["subscription"]["topic"]
    second = client.post("/api/me/rotate", headers=H).json()["subscription"]["topic"]
    assert second != first


def test_me_only_touches_own_record():
    client = alice()
    client.put("/api/me/subscription", json={"enabled": True}, headers=H)
    admin_before = stonepi_notify.enable_subscription(ADMIN, username="alex", is_admin=True)
    # Body fields naming another user are ignored; the session decides whose record changes.
    client.put("/api/me/subscription", json={"user": ADMIN, "enabled": False}, headers=H)
    assert stonepi_notify.get_subscription(ADMIN) == admin_before
    assert stonepi_notify.get_subscription(ALICE)["enabled"] is False


def test_me_falls_back_to_session_when_auth_unreachable(monkeypatch):
    monkeypatch.setattr(me_routes, "load_people", lambda: None)
    body = client_for(BOB, username="bob").get("/api/me/subscription").json()
    # Session has no NewsCast can_use_ntfy capability -> not allowed.
    assert body["allowed"] is False
    assert admin().get("/api/me/subscription").json()["allowed"] is True


# -- Notify's own top-bar bell -------------------------------------------------


def test_notify_bell_opens_every_app_panel_like_dashboard_home():
    html = admin().get("/history").text
    bell = html.find("data-sp-bell")
    assert 0 < bell < html.find('aria-label="Account:')  # shared header: bell, then the avatar menu
    assert 'data-sp-app="dashboard"' in html  # the Dashboard's every-app panel, built in-process
    assert "Set up phone alerts" in html and "/me/notifications" in html
    stonepi_notify.enable_subscription(ADMIN, username="alex", is_admin=True)
    html = admin().get("/history").text
    assert "Set up phone alerts" not in html and "sp-bell has-dot" not in html


def test_notify_uses_shared_header_and_drops_home_from_nav():
    html = admin().get("/displays").text
    assert "sign-out" not in html  # the old sign-out icon is gone; Log out lives in the avatar menu
    assert 'class="sp-menu-logout"' in html and 'action="/logout"' in html
    nav = html[html.index('<nav class="nav"') :]
    assert "<span>Home</span>" not in nav[: nav.index("</nav>")]


_real_load_people = people.load_people  # the autouse fixture stubs it per test


def test_roster_backs_off_after_auth_failure(monkeypatch):
    calls = []
    monkeypatch.setattr(people, "_fetch", lambda: calls.append(1))  # None: Auth failed
    people.reset_cache()
    assert _real_load_people() is None
    assert _real_load_people() is None
    assert len(calls) == 1
    people.reset_cache()


def test_notify_bell_hidden_while_household_alerts_off():
    stonepi_notify.save_destinations({"ntfy": {"enabled": False}})
    assert 'class="icon-btn sp-bell' not in admin().get("/history").text


def test_notify_bell_no_dot_after_turning_alerts_off():
    stonepi_notify.enable_subscription(ADMIN, username="alex", is_admin=True)
    stonepi_notify.disable_subscription(ADMIN)
    html = admin().get("/history").text
    assert "data-sp-bell" in html and "Set up phone alerts" not in html


# -- Phone alerts page (/alerts) ----------------------------------------------------


def _post(client, path, **form):
    return client.post(path, data={"csrf_token": CSRF, **form}, follow_redirects=False)


def test_old_settings_links_redirect():
    c = admin()
    for tab, target in (("", "/alerts"), ("destinations", "/alerts"), ("prefs", "/alerts#choose"),
                        ("history", "/history"), ("about", "/about")):
        r = c.get(f"/settings?tab={tab}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == target, tab


def test_first_run_card_when_alerts_off():
    stonepi_notify.save_destinations({"ntfy": {"enabled": False}})
    html = admin().get("/alerts").text
    assert "Turn on phone alerts" in html and "Recommended" in html
    assert "Setup ·" not in html and 'id="choose"' not in html


def test_connect_with_ntfy_sh():
    stonepi_notify.save_destinations({"ntfy": {"enabled": False, "server": "https://old.example"}})
    r = _post(admin(), "/alerts/connect", server_choice="ntfysh")
    assert r.headers["location"].endswith("#choose")
    ntfy = stonepi_notify.load_destinations()["ntfy"]
    assert ntfy["enabled"] is True and ntfy["server"] == "https://ntfy.sh"


def test_connect_own_server_needs_address(own_server):
    stonepi_notify.save_destinations({"ntfy": {"enabled": False}})
    r = _post(admin(), "/alerts/connect", server_choice="own", server="")
    assert "err=" in r.headers["location"]
    assert stonepi_notify.load_destinations()["ntfy"]["enabled"] is False
    _post(admin(), "/alerts/connect", server_choice="own", server="https://ntfy.example.com", auth="token")
    assert stonepi_notify.load_destinations()["ntfy"]["server"] == "https://ntfy.example.com"


def test_checklist_shows_progress_and_next_step():
    stonepi_notify.save_prefs({"events": {}})
    html = admin().get("/alerts").text
    assert "Setup · 1 of 3 done" in html  # connected; who can use alerts is optional, not a step
    assert "Approve all except admin-only" in html
    assert "2 of 3 household members" in html  # admin counts (always on) + Alice
    assert '<li class="is-optional">' in html and ">?</span>" in html
    assert "Not set up on your phone yet" in html


def test_approve_all_except_admin_only():
    stonepi_notify.save_prefs({"events": {"studio.site_published": {"approved": False, "admin_only": True, "urgent": False}}})
    r = _post(admin(), "/alerts/approve-recommended")
    location = r.headers["location"]
    assert "Disk%20warning" in location and "AI%20unavailable" in location
    assert "Network%20backup%20failed" in location and "left%20for%20you%20to%20decide" in location
    events = stonepi_notify.load_prefs()["events"]
    assert events["pricewatch.price_drop"]["approved"] is True
    assert events["studio.site_published"] == {"approved": True, "admin_only": True, "urgent": False}  # flags kept
    assert "system.disk_warning" not in events  # admin-only left undecided


def test_all_set_shows_summary_and_last_delivery(fresh):
    stonepi_notify.save_prefs({"events": {"pricewatch.price_drop": True}})
    stonepi_notify.enable_subscription(ADMIN, username="alex", is_admin=True)
    stonepi_notify.append_history(channel="ntfy", ok=True, title="Deal", message="Sent to 2 of 2 recipient(s).",
                                  deliveries=[{"ok": True}, {"ok": True}])
    html = admin().get("/alerts").text
    assert "Phone alerts are on" in html and "Setup ·" not in html
    assert "sent to 2 phones" in html


def test_last_failed_delivery_is_shown():
    stonepi_notify.append_history(channel="ntfy", ok=False, title="Deal", message="server didn't answer")
    html = admin().get("/alerts").text
    assert "Last alert failed" in html and "server didn&#39;t answer" in html


def test_people_switch_calls_auth(fresh):
    html = admin().get("/alerts").text
    assert "Alice" in html and "Bob" in html and "admin, always on" in html
    _post(admin(), f"/alerts/people/{BOB}", phone_alerts="1")
    _post(admin(), f"/alerts/people/{ALICE}")
    assert fresh["toggles"] == [(BOB, True), (ALICE, False)]


def test_people_unavailable_message(monkeypatch):
    monkeypatch.setattr(people, "auth_users", lambda cookies: None)
    html = admin().get("/alerts").text
    assert "Couldn&#39;t load the household" in html


def test_send_test_prefers_own_phone(fresh):
    r = _post(admin(), "/alerts/test")
    assert "err=" in r.headers["location"]  # no phone, no household channel
    stonepi_notify.save_destinations({"ntfy": {"household_topic": "kitchen-abc"}})
    _post(admin(), "/alerts/test")
    assert fresh["sent"][-1]["topic"] == "kitchen-abc"
    topic = stonepi_notify.enable_subscription(ADMIN, username="alex", is_admin=True)["topic"]
    r = _post(admin(), "/alerts/test")
    assert fresh["sent"][-1]["topic"] == topic and "your%20phone" in r.headers["location"]


def test_turn_off_from_advanced():
    _post(admin(), "/alerts/connection", action="off")
    assert stonepi_notify.load_destinations()["ntfy"]["enabled"] is False


def test_admin_summary_api():
    stonepi_notify.save_prefs({"events": {"pricewatch.price_drop": True}})
    body = admin().get("/api/admin/summary").json()
    assert body["ok"] is True
    assert body["alerts"]["enabled"] is True and body["alerts"]["approved"] == 1
    assert body["alerts"]["people_on"] == 2 and body["alerts"]["needs_attention"] is False
    assert body["displays"]["carthing"] == {"enabled": False, "connected": False}
    assert alice().get("/api/admin/summary").status_code == 403


def test_summary_needs_attention_when_last_send_failed():
    stonepi_notify.save_prefs({"events": {"pricewatch.price_drop": True}})
    stonepi_notify.append_history(channel="ntfy", ok=False, title="Deal", message="boom")
    assert admin().get("/api/admin/summary").json()["alerts"]["needs_attention"] is True


def test_nav_has_phone_alerts_and_history():
    html = admin().get("/displays").text
    assert 'href="/alerts"' in html and 'href="/history"' in html and 'href="/settings"' not in html


def test_admin_pages_link_back_to_dashboard_settings():
    import re

    c = admin()
    for path in ("/alerts", "/displays", "/history", "/about"):
        html = c.get(path).text
        m = re.search(r'<a class="settings-back" href="([^"]+)">&larr; Settings</a>', html)
        assert m, path
        assert m.group(1).endswith("/settings"), (path, m.group(1))
    html = c.get("/displays/dashboard").text
    assert '<a class="settings-back" href="/displays">&larr; Displays</a>' in html


# -- /api/me/apps/{app}: the header bell panel -----------------------------------


def _deliver_to(uid: str, event_id: str, *, ok: bool = True, title: str = "Lamp hit £40") -> None:
    stonepi_notify.append_history(
        channel="ntfy",
        ok=ok,
        title=title,
        source=event_id.split(".")[0],
        event_id=event_id,
        deliveries=[{"kind": "user", "user": uid, "topic": "stonepi-…", "ok": ok, "silent": False, "message": "" if ok else "HTTP 500"}],
    )


def _approve(*event_ids: str) -> None:
    prefs = stonepi_notify.load_prefs()
    prefs.setdefault("events", {}).update({e: {"approved": True} for e in event_ids})
    stonepi_notify.save_prefs(prefs)


def test_app_panel_lists_this_apps_alerts_and_ticks():
    _approve("pricewatch.target_reached", "pricewatch.price_drop", "newscast.publication_available")
    stonepi_notify.enable_subscription(ALICE, username="alice")
    stonepi_notify.save_subscription(ALICE, {"events": {"pricewatch.target_reached": True}})
    body = alice().get("/api/me/apps/pricewatch").json()
    assert body["enabled"] is True and body["needs_setup"] is False
    assert [(e["id"], e["ticked"]) for e in body["events"]] == [
        ("pricewatch.target_reached", True),
        ("pricewatch.price_drop", False),
    ]
    assert body["last"] is None and body["unseen"] is False


def test_app_panel_last_alert_is_your_own_delivery_from_that_app():
    _deliver_to(ALICE, "pricewatch.target_reached", title="Mine")
    _deliver_to(BOB, "pricewatch.price_drop", title="Bob's")
    _deliver_to(ALICE, "newscast.publication_available", title="Other app")
    body = alice().get("/api/me/apps/pricewatch").json()
    assert body["last"]["title"] == "Mine" and body["last"]["ok"] is True
    assert body["unseen"] is True


def test_app_panel_seen_clears_the_dot_until_the_next_alert():
    client = alice()
    _deliver_to(ALICE, "pricewatch.target_reached")
    assert client.post("/api/me/apps/pricewatch/seen").status_code == 403  # CSRF
    res = client.post("/api/me/apps/pricewatch/seen", data={"csrf_token": CSRF})
    assert res.status_code == 200 and res.json()["seen_at"]
    assert client.get("/api/me/apps/pricewatch").json()["unseen"] is False
    _deliver_to(ALICE, "pricewatch.price_drop", ok=False)
    body = client.get("/api/me/apps/pricewatch").json()
    assert body["unseen"] is True and body["last"]["ok"] is False and body["last"]["message"] == "HTTP 500"


def test_app_panel_needs_sign_in_and_a_known_app():
    assert client_for(None).get("/api/me/apps/pricewatch").status_code == 401
    assert alice().get("/api/me/apps/nope").status_code == 404
    assert alice().post("/api/me/apps/nope/seen", headers=H).status_code == 404


def test_app_panel_without_phone_alerts_permission_is_empty():
    body = client_for(BOB, username="bob").get("/api/me/apps/pricewatch").json()
    assert body["allowed"] is False and body["events"] == [] and body["last"] is None


def test_dashboard_scope_covers_every_app_with_recent_alerts():
    _approve("pricewatch.target_reached", "newscast.publication_available")
    stonepi_notify.enable_subscription(ALICE, username="alice")
    _deliver_to(ALICE, "newscast.publication_available", title="Paper")
    _deliver_to(ALICE, "pricewatch.target_reached", title="Lamp")
    _deliver_to(BOB, "pricewatch.target_reached", title="Not mine")
    body = alice().get("/api/me/apps/dashboard").json()
    assert {e["app"] for e in body["events"]} == {"pricewatch", "newscast"}
    assert [(r["title"], r["app_label"]) for r in body["recent"]] == [("Lamp", "PriceWatch"), ("Paper", "NewsCast")]
    assert body["last"]["title"] == "Lamp" and body["unseen"] is True


def test_clear_hides_panel_entries_for_you_only_and_keeps_history():
    import time

    _approve("pricewatch.target_reached", "newscast.publication_available")
    stonepi_notify.enable_subscription(ALICE, username="alice")
    _deliver_to(ALICE, "newscast.publication_available", title="Paper")
    _deliver_to(ALICE, "pricewatch.target_reached", title="Lamp")
    _deliver_to(BOB, "pricewatch.target_reached", title="Bob's lamp")
    client = alice()
    assert client.post("/api/me/apps/pricewatch/clear").status_code == 403  # CSRF
    assert client.post("/api/me/apps/nope/clear", data={"csrf_token": CSRF}).status_code == 404
    time.sleep(0.01)
    # Clearing PriceWatch hides just PriceWatch's alerts (there and on the Dashboard).
    assert client.post("/api/me/apps/pricewatch/clear", data={"csrf_token": CSRF}).json()["ok"] is True
    assert client.get("/api/me/apps/pricewatch").json()["last"] is None
    assert [r["title"] for r in client.get("/api/me/apps/dashboard").json()["recent"]] == ["Paper"]
    # Bob's panel is untouched; Notify's history still has every delivery.
    bob_titles = [e["title"] for e in stonepi_notify.load_history()]
    assert {"Paper", "Lamp", "Bob's lamp"} <= set(bob_titles)
    # Clearing the Dashboard clears every app; something new shows again.
    client.post("/api/me/apps/dashboard/clear", data={"csrf_token": CSRF})
    assert client.get("/api/me/apps/dashboard").json()["recent"] == []
    assert client.get("/api/me/apps/newscast").json()["last"] is None
    time.sleep(0.01)
    _deliver_to(ALICE, "newscast.publication_available", title="Tomorrow's paper")
    assert client.get("/api/me/apps/dashboard").json()["recent"][0]["title"] == "Tomorrow's paper"



# -- own ntfy server: sign-in checked on save, named stonepi- topics -------------------------


@pytest.fixture
def own_server(monkeypatch):
    """No network and no real Vault: record checks and secrets instead."""
    from app import phone_alerts

    box = {"checks": [], "secrets": {}, "check": {"ok": True, "message": "Sent.", "status": 200}}

    def fake_check(server, **kwargs):
        box["checks"].append((server, kwargs))
        return dict(box["check"])

    monkeypatch.setattr(stonepi_notify, "check_ntfy", fake_check)
    monkeypatch.setattr(stonepi_notify, "vault_ntfy_password", lambda: box["secrets"].get("STONEPI_NTFY_PASSWORD", ""))
    monkeypatch.setattr(stonepi_notify, "vault_ntfy_token", lambda: box["secrets"].get("STONEPI_NTFY_TOKEN", ""))
    monkeypatch.setattr(phone_alerts, "_save_secret", lambda key, value: box["secrets"].__setitem__(key, value) or True)
    return box


def test_back_to_ntfy_sh_keeps_the_own_servers_sign_in_away(own_server):
    own = "https://ntfy.home.example"
    own_server["secrets"]["STONEPI_NTFY_PASSWORD"] = "s3cret"
    for signed in (own, ""):  # "" = connected before StonePi kept which server a sign-in is for
        for path, form in (
            ("/alerts/connect", {"server_choice": "ntfysh"}),
            ("/alerts/connection", {"action": "save", "server": "https://ntfy.sh", "auth": "password", "username": "stonepi"}),
        ):
            stonepi_notify.save_destinations({"ntfy": {
                "enabled": True, "server": own, "auth": "password", "username": "stonepi", "signin_server": signed}})
            _post(admin(), path, **form)
            ntfy = stonepi_notify.load_destinations()["ntfy"]
            assert ntfy["server"] == "https://ntfy.sh" and ntfy["signin_server"] == own
            assert stonepi_notify.auth_header(ntfy, password="s3cret") is None
    _post(admin(), "/alerts/connection", action="save", server=own, auth="password", username="stonepi")
    ntfy = stonepi_notify.load_destinations()["ntfy"]
    assert stonepi_notify.auth_header(ntfy, password="s3cret").startswith("Basic ")


def test_connect_own_server_with_username_and_password(own_server):
    stonepi_notify.save_destinations({"ntfy": {"enabled": False}})
    r = _post(admin(), "/alerts/connect", server_choice="own", server="https://ntfy.home.example/",
              auth="password", username="stonepi", password="s3cret")
    assert r.headers["location"].endswith("#choose"), r.headers["location"]
    assert own_server["checks"] == [
        ("https://ntfy.home.example", {"auth": "password", "token": None, "username": "stonepi", "password": "s3cret"})
    ]
    assert own_server["secrets"] == {"STONEPI_NTFY_PASSWORD": "s3cret"}
    ntfy = stonepi_notify.load_destinations()["ntfy"]
    assert (ntfy["enabled"], ntfy["server"], ntfy["auth"], ntfy["username"]) == (
        True, "https://ntfy.home.example", "password", "stonepi")
    assert "s3cret" not in str(ntfy)


def test_connect_refused_sign_in_turns_nothing_on(own_server):
    stonepi_notify.save_destinations({"ntfy": {"enabled": False}})
    own_server["check"] = {"ok": False, "status": 401, "message": "The ntfy server refused StonePi's sign-in."}
    r = _post(admin(), "/alerts/connect", server_choice="own", server="https://ntfy.home.example",
              auth="password", username="stonepi", password="wrong")
    assert "refused" in r.headers["location"].replace("%20", " ")
    ntfy = stonepi_notify.load_destinations()["ntfy"]
    assert ntfy["enabled"] is False
    assert ntfy["server"] == "https://ntfy.home.example" and ntfy["username"] == "stonepi"  # kept for the next try
    assert own_server["secrets"] == {}  # an unchecked password is never stored


def test_connect_password_sign_in_needs_username_and_password(own_server):
    stonepi_notify.save_destinations({"ntfy": {"enabled": False}})
    r = _post(admin(), "/alerts/connect", server_choice="own", server="https://ntfy.home.example", auth="password", password="x")
    assert "username" in r.headers["location"]
    r = _post(admin(), "/alerts/connect", server_choice="own", server="https://ntfy.home.example", auth="password", username="u")
    assert "password" in r.headers["location"]
    assert own_server["checks"] == []


def test_advanced_checks_own_server_and_keeps_saved_password(own_server):
    own_server["secrets"]["STONEPI_NTFY_PASSWORD"] = "saved"
    stonepi_notify.save_destinations({"ntfy": {"enabled": True, "server": "https://ntfy.home.example",
                                               "auth": "password", "username": "stonepi"}})
    r = _post(admin(), "/alerts/connection", action="save", server="https://ntfy.home.example",
              auth="password", username="stonepi", password="", default_priority="3")
    assert "msg=Saved." in r.headers["location"]
    assert own_server["checks"][0][1]["password"] is None  # blank = check with the saved one
    own_server["check"] = {"ok": False, "status": 403, "message": "can't send"}
    r = _post(admin(), "/alerts/connection", action="save", server="https://other.example",
              auth="token", token="tk_new", default_priority="3")
    assert "err=Not%20saved" in r.headers["location"]
    assert stonepi_notify.load_destinations()["ntfy"]["server"] == "https://ntfy.home.example"
    assert "STONEPI_NTFY_TOKEN" not in own_server["secrets"]


def test_alerts_page_shows_sign_in_and_access_rule(own_server):
    stonepi_notify.save_destinations({"ntfy": {"enabled": True, "server": "https://ntfy.home.example",
                                               "auth": "password", "username": "stonepi"}})
    html = admin().get("/alerts").text
    assert 'name="auth" value="password" checked' in html
    assert "ntfy access stonepi 'stonepi-*' write-only" in html


def _own(server="https://ntfy.home.example"):
    stonepi_notify.save_destinations({"ntfy": {"enabled": True, "server": server, "auth": "password", "username": "stonepi"}})


def test_me_own_server_suggests_stonepi_username_topic():
    _own()
    body = alice().get("/api/me/subscription").json()
    assert body["topics"]["named"] is True
    assert body["topics"]["suggested"] == "stonepi-alice"
    assert body["topics"]["suggested_suffix"] == "alice"
    assert body["needs_setup"] is True


def test_me_own_server_turn_on_needs_a_topic():
    _own()
    r = alice().put("/api/me/subscription", json={"enabled": True}, headers=H)
    assert r.status_code == 400 and "topic" in r.json()["message"]


def test_me_own_server_turn_on_with_named_topic(fresh):
    _own()
    body = alice().put("/api/me/subscription", json={"enabled": True, "topic": "alice-phone"}, headers=H).json()
    assert body["subscription"]["topic"] == "stonepi-alice-phone"
    assert body["subscription"]["ready"] is True and body["needs_setup"] is False
    assert body["subscribe"]["web_url"] == "https://ntfy.home.example/stonepi-alice-phone"
    assert body["subscribe"]["app_url"] == "ntfy://ntfy.home.example/stonepi-alice-phone"
    assert fresh["sent"][-1]["topic"] == "stonepi-alice-phone"  # checked by sending to it
    assert fresh["sent"][-1]["event_id"] == "notify.topic_check"


def test_me_own_server_prefix_is_fixed_and_pasted_topic_works():
    _own()
    body = alice().put("/api/me/subscription", json={"enabled": True, "topic": "stonepi-alice"}, headers=H).json()
    assert body["subscription"]["topic"] == "stonepi-alice"
    for bad in ("", "has space", "slash/topic", "x" * 60):
        r = alice().put("/api/me/subscription", json={"topic": bad}, headers=H)
        assert r.status_code == 400, bad
    assert stonepi_notify.get_subscription(ALICE)["topic"] == "stonepi-alice"


def test_me_own_server_topic_taken_by_someone_else():
    _own()
    admin().put("/api/me/subscription", json={"enabled": True, "topic": "family"}, headers=H)
    r = alice().put("/api/me/subscription", json={"enabled": True, "topic": "FAMILY"}, headers=H)
    assert r.status_code == 409 and "someone else" in r.json()["message"]
    # Suggestions skip a taken name.
    admin().put("/api/me/subscription", json={"topic": "alice"}, headers=H)
    assert alice().get("/api/me/subscription").json()["topics"]["suggested"] == "stonepi-alice-2"


def test_me_own_server_change_topic_refused_by_server_keeps_old(fresh, monkeypatch):
    _own()
    alice().put("/api/me/subscription", json={"enabled": True, "topic": "alice"}, headers=H)
    monkeypatch.setattr(stonepi_notify, "deliver_ntfy", lambda **kw: {"ok": False, "status": 403, "message": "forbidden"})
    r = alice().put("/api/me/subscription", json={"topic": "alice-new"}, headers=H)
    assert r.status_code == 502
    assert "write access to stonepi-*" in r.json()["message"]
    assert stonepi_notify.get_subscription(ALICE)["topic"] == "stonepi-alice"


def test_me_own_server_change_topic_and_no_rotate():
    _own()
    client = alice()
    client.put("/api/me/subscription", json={"enabled": True, "topic": "alice"}, headers=H)
    body = client.put("/api/me/subscription", json={"topic": "alice-ipad"}, headers=H).json()
    assert body["subscription"]["topic"] == "stonepi-alice-ipad"
    assert client.post("/api/me/rotate", headers=H).status_code == 409


def test_me_topic_is_not_named_on_ntfy_sh():
    r = alice().put("/api/me/subscription", json={"enabled": True, "topic": "alice"}, headers=H)
    assert r.status_code == 409
    assert alice().get("/api/me/subscription").json()["topics"]["named"] is False


def test_server_move_asks_for_a_topic_again_and_skips_old_topic(fresh):
    client = alice()
    old = client.put("/api/me/subscription", json={"enabled": True, "events": {"newscast.publication_available": True}},
                     headers=H).json()["subscription"]["topic"]
    _own()
    body = client.get("/api/me/subscription").json()
    assert body["needs_setup"] is True and body["topics"]["moved"] is True and body["subscribe"] is None
    assert client.get("/api/me/apps/dashboard").json()["needs_setup"] is True
    # An alert now goes nowhere for Alice: her ntfy.sh topic isn't used on the new server.
    subs = {uid: sub for uid, sub in stonepi_notify.load_subscriptions().items()
            if stonepi_notify.topic_ready(sub, "https://ntfy.home.example")}
    assert ALICE not in subs and old
    body = client.put("/api/me/subscription", json={"enabled": True, "topic": "alice"}, headers=H).json()
    assert body["needs_setup"] is False and body["subscription"]["topic"] == "stonepi-alice"


def test_http_server_link_tells_the_app_not_to_use_https():
    _own("http://192.168.0.50:2586")
    body = alice().put("/api/me/subscription", json={"enabled": True, "topic": "alice"}, headers=H).json()
    assert body["subscribe"]["app_url"] == "ntfy://192.168.0.50:2586/stonepi-alice?secure=false"


def test_admin_test_skips_a_topic_from_the_old_server(fresh):
    admin().put("/api/me/subscription", json={"enabled": True}, headers=H)  # ntfy.sh topic
    _own()
    r = _post(admin(), "/alerts/test")
    assert "err=" in r.headers["location"]
    assert not any(m.get("event_id") == "notify.test" for m in fresh["sent"])


def test_an_alert_no_one_chose_is_not_a_failure():
    from datetime import datetime

    from app.phone_alerts import _local

    stonepi_notify.save_destinations({"ntfy": {"enabled": True, "household_topic": ""}})
    stonepi_notify.save_prefs({"events": {"system.network_backup_sent": True}})
    stonepi_notify.append_history(channel="ntfy", ok=False, title="Network backup sent",
                                  message="No one is subscribed to this alert.", deliveries=[])
    assert "Last alert failed" not in admin().get("/alerts").text
    assert admin().get("/api/admin/summary").json()["alerts"]["needs_attention"] is False
    html = admin().get("/history").text
    assert "Not sent: no one has chosen this alert." in html and "✕" not in html
    # Times are shown in the Pi's own timezone.
    stamp = "2026-12-23T08:24:17+00:00"
    assert _local(stamp) == datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M:%S")
