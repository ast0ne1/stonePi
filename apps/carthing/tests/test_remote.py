"""IR remote (F24): key → action mapping, the panel's long poll, learn mode, playback on the Pi."""

from __future__ import annotations

import json
import os
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from stonepi_auth.internal import sign_internal, sign_internal_v2
from stonepi_display import carthing

from app import remote as remote_mod
from app import routes, state

SECRET = "carthing-remote-secret"
TOKEN = "device-token-remote"
REAL_MUSIC_RUN = routes.music_run
REAL_RADIO_RUN = routes.radio_run


def _panel(config: dict | None = None, *, enabled: bool = True) -> dict:
    record = {"enabled": False, "hash": "", "salt": "", "max_attempts": 3, "lockout_s": 60}
    return {
        "ok": True,
        "enabled": enabled,
        "token_hash": carthing.hash_token(TOKEN),
        "pin": record,
        "config": config or carthing.default_config(),
        "rev": "r1",
    }


@pytest.fixture
def env(monkeypatch):
    panel = {"value": _panel()}
    monkeypatch.setattr(state, "session_secret", lambda: SECRET)
    monkeypatch.setattr(state, "panel_state", lambda draft=False: panel["value"])
    fresh = remote_mod.Remote()
    monkeypatch.setattr(remote_mod, "remote", fresh)
    fresh.get_config = routes._remote_config
    played: list[tuple[str, str, object]] = []

    def fake_music(cfg, cmd, arg):
        played.append(("music", cmd, arg))
        return {"ok": True, "message": "Volume 40%" if cmd == "vol" else ""}

    def fake_radio(cfg, cmd, arg):
        played.append(("radio", cmd, arg))
        return {"ok": True, "message": "", "volume": 0.5} if cmd == "vol" else {"ok": True, "message": "Playing FIP."}

    monkeypatch.setattr(routes, "music_run", fake_music)
    monkeypatch.setattr(routes, "radio_run", fake_radio)
    fresh.run_playback = routes.remote_playback
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    client.cookies.set(routes.TOKEN_COOKIE, TOKEN)
    return client, panel, fresh, played


def _settle(r: remote_mod.Remote) -> None:
    r._pool.shutdown(wait=True)
    r._pool = remote_mod.ThreadPoolExecutor(max_workers=1)


# ── config ─────────────────────────────────────────────────────────────────


def test_default_config_maps_the_usual_keys():
    cfg = carthing.normalize_config({})
    keys = {r["key"]: r["action"] for r in cfg["remote"]["keys"]}
    assert keys["KEY_ENTER"] == "select"
    assert keys["KEY_PLAYPAUSE"] == "music:play_pause"
    assert keys["KEY_VOLUMEUP"] == "music:vol_up"
    # Flirc's Full Keyboard has no media keys: its spare keys are mapped too.
    assert keys["KEY_F13"] == "music:play_pause" and keys["KEY_PAGEUP"] == "music:vol_up"
    assert keys["KEY_END"] == "radio:play_pause" and keys["KEY_1"] == "radio:preset:1" and keys["KEY_4"] == "radio:preset:4"
    assert len(cfg["remote"]["keys"]) <= carthing.MAX_REMOTE_KEYS


def test_normalize_remote_cleans_rows():
    cfg = carthing.normalize_config(
        {
            "remote": {
                "keys": [
                    {"key": "key_f13", "label": "  Red   button ", "action": "radio:preset:1"},
                    {"key": "KEY_F13", "label": "dupe", "action": "home"},
                    {"key": "rm -rf", "label": "bad", "action": "home"},
                    {"key": "KEY_F14", "label": "", "action": "not-an-action"},
                    "junk",
                ]
            }
        }
    )
    rows = cfg["remote"]["keys"]
    assert [r["key"] for r in rows] == ["KEY_F13", "KEY_F14"]
    assert rows[0] == {"key": "KEY_F13", "label": "Red button", "action": "radio:preset:1"}
    assert rows[1]["label"] == "F14" and rows[1]["action"] is None
    # An empty list stays empty (everything forgotten), not back to the defaults.
    assert carthing.normalize_config({"remote": {"keys": []}})["remote"]["keys"] == []


def test_disallowed_action_keeps_the_row_without_its_action():
    allowed = [a for a in carthing.ACTION_IDS if a != "music:next"]
    cfg = carthing.normalize_config(
        {"allowed_actions": allowed, "actions_known": list(carthing.ACTION_IDS),
         "remote": {"keys": [{"key": "KEY_F20", "label": "Skip", "action": "music:next"}]}}
    )
    assert cfg["remote"]["keys"] == [{"key": "KEY_F20", "label": "Skip", "action": None}]


# ── key names and the reader's event parsing ──────────────────────────────


def test_key_names():
    assert remote_mod.key_name(28) == "KEY_ENTER"
    assert remote_mod.key_name(2) == "KEY_1" and remote_mod.key_name(11) == "KEY_0"
    assert remote_mod.key_name(183) == "KEY_F13" and remote_mod.key_name(194) == "KEY_F24"
    assert remote_mod.key_name(164) == "KEY_PLAYPAUSE"
    assert remote_mod.key_name(30) == "KEY_A" and remote_mod.key_name(50) == "KEY_M"
    assert remote_mod.key_name(999) == "KEY_999"
    assert all(carthing.remote_key_ok(n) for n in remote_mod.KEY_NAMES.values())


@pytest.mark.skipif(not hasattr(os, "pipe") or os.name == "nt", reason="select() on pipes needs POSIX")
def test_reader_acts_on_key_down_only(monkeypatch):
    r = remote_mod.Remote()
    seen: list[str] = []
    monkeypatch.setattr(r, "press", lambda key: seen.append(key))
    monkeypatch.setattr(r, "_scan", lambda: None)
    rfd, wfd = os.pipe()
    os.set_blocking(rfd, False)
    r._devices["/dev/input/event9"] = {"fd": rfd, "name": "flirc.tv flirc", "grabbed": True}
    ev = remote_mod._EVENT
    os.write(wfd, ev.pack(0, 0, 1, 28, 1) + ev.pack(0, 0, 1, 28, 2) + ev.pack(0, 0, 1, 28, 0) + ev.pack(0, 0, 0, 0, 0))
    r._thread = threading.Thread(target=r._run, daemon=True)
    r._thread.start()
    deadline = time.time() + 3
    while not seen and time.time() < deadline:
        time.sleep(0.02)
    r._stop.set()
    r._thread.join(timeout=3)
    os.close(wfd)
    assert seen == ["KEY_ENTER"]


# ── press → panel or Pi ───────────────────────────────────────────────────


def test_screen_key_goes_to_the_panel(env):
    client, _panel_ref, r, played = env
    first = client.get("/remote/wait", params={"since": -1}).json()
    assert first["ok"] and first["events"] == []
    out = r.press("KEY_ENTER")
    assert out == {"ok": True, "action": "select", "where": "panel"}
    got = client.get("/remote/wait", params={"since": first["seq"]}).json()
    assert [e["input"] for e in got["events"]] == ["select"]
    assert played == []


def test_playback_key_runs_on_the_pi_and_tells_the_panel(env):
    client, _panel_ref, r, played = env
    seq = client.get("/remote/wait", params={"since": -1}).json()["seq"]
    assert r.press("KEY_VOLUMEUP")["where"] == "pi"
    _settle(r)
    step = int(carthing.default_music()["volume_step"])
    assert played == [("music", "vol", step)]
    got = client.get("/remote/wait", params={"since": seq}).json()
    assert got["events"][0]["done"] == "music:vol_up" and got["events"][0]["message"] == "Volume 40%"


def test_radio_preset_and_volume_steps(env):
    _client, panel, r, played = env
    cfg = carthing.normalize_config(
        {"remote": {"keys": [
            {"key": "KEY_F13", "label": "FIP", "action": "radio:preset:2"},
            {"key": "KEY_F14", "label": "Quieter", "action": "radio:vol_down"},
        ]}}
    )
    panel["value"] = _panel(cfg)
    r.press("KEY_F13")
    r.press("KEY_F14")
    _settle(r)
    assert played == [("radio", "preset", "2"), ("radio", "vol", -1)]


def test_unmapped_disallowed_and_panel_off(env):
    _client, panel, r, played = env
    assert r.press("KEY_F24")["ok"] is False
    panel["value"] = _panel(enabled=False)
    assert r.press("KEY_ENTER") == {"ok": False, "message": "The Car Thing panel is off."}
    assert played == []


def test_debounce_drops_a_double_send(env):
    _client, _panel_ref, r, _played = env
    assert r.press("KEY_ENTER")["action"] == "select"
    assert r.press("KEY_ENTER") == {"ok": True, "ignored": "repeat"}


def test_learn_reports_the_key_instead_of_acting(env):
    client, _panel_ref, r, _played = env
    seq = client.get("/remote/wait", params={"since": -1}).json()["seq"]
    assert r.learn()["ok"]
    assert r.status()["learning"] is True
    assert r.press("KEY_F17") == {"ok": True, "learned": "KEY_F17"}
    st = r.status()
    assert st["learning"] is False and st["learned"]["key"] == "KEY_F17" and st["last_key"]["key"] == "KEY_F17"
    assert r.wait(seq, 0.01)["events"] == []


def test_stale_events_are_not_replayed(env, monkeypatch):
    _client, _panel_ref, r, _played = env
    seq = r.wait(-1, 0)["seq"]
    r.press("KEY_HOME")
    monkeypatch.setattr(remote_mod, "EVENT_TTL_S", -1.0)
    assert r.wait(seq, 0.01)["events"] == []


# ── routes ────────────────────────────────────────────────────────────────


def test_wait_is_device_only(env):
    client, _panel_ref, _r, _played = env
    client.cookies.clear()
    assert client.get("/remote/wait").status_code == 403


def test_client_config_turns_the_poll_on_for_the_device_only(env):
    client, _panel_ref, _r, _played = env
    html = client.get("/").text
    assert '"remote":true' in html


def test_internal_routes_are_signed(env):
    client, _panel_ref, r, _played = env
    assert client.get("/internal/remote/status").status_code == 403
    assert client.post("/internal/remote/learn").status_code == 403
    st = client.get("/internal/remote/status", headers=sign_internal(SECRET, "GET", "/internal/remote/status")).json()
    assert st["ok"] and st["devices"] == []
    assert client.post("/internal/remote/learn", headers=sign_internal(SECRET, "POST", "/internal/remote/learn")).json()["ok"]
    assert r.status()["learning"] is True


def test_internal_press_needs_a_v2_signature_over_the_body(env):
    client, _panel_ref, _r, _played = env
    raw = json.dumps({"key": "KEY_HOME"}).encode()
    path = "/internal/remote/press"
    # v1 (no body in the signature) is refused.
    assert client.post(path, content=raw, headers=sign_internal(SECRET, "POST", path)).status_code == 403
    ok = client.post(path, content=raw, headers={**sign_internal_v2(SECRET, "POST", path, raw), "Content-Type": "application/json"})
    assert ok.json() == {"ok": True, "action": "home", "where": "panel"}
    bad = json.dumps({"key": "nope"}).encode()
    assert client.post(path, content=bad, headers=sign_internal_v2(SECRET, "POST", path, bad)).status_code == 400


def test_remote_playback_maps_actions_to_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(routes, "music_run", lambda cfg, cmd, arg: calls.append(("m", cmd, arg)) or {"ok": True, "denied": False})
    monkeypatch.setattr(routes, "radio_run", lambda cfg, cmd, arg: calls.append(("r", cmd, arg)) or {"ok": True})
    cfg = carthing.normalize_config({"music": {"volume_step": 6}})
    routes.remote_playback(cfg, "music:play_pause")
    routes.remote_playback(cfg, "music:vol_down")
    routes.remote_playback(cfg, "music:preset:3")
    routes.remote_playback(cfg, "radio:stop")
    assert calls == [("m", "play_pause", None), ("m", "vol", -6), ("m", "preset", "3"), ("r", "stop", None)]
    assert routes.remote_playback(cfg, "home")["ok"] is False


def test_radio_and_music_commands_still_refuse_disallowed():
    cfg = carthing.normalize_config({"allowed_actions": ["home", "back"], "actions_known": list(carthing.ACTION_IDS)})
    assert REAL_RADIO_RUN(cfg, "stop", None)["denied"] is True
    assert REAL_MUSIC_RUN(cfg, "play_pause", None)["denied"] is True
