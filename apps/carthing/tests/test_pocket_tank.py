"""Pocket Tank on the Car Thing: catalog surfaces, frames, touch proxy."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from stonepi_display import carthing

from app import routes, state, tank

from test_panel import SECRET, TOKEN, _panel


def _client(monkeypatch, config=None):
    panel = {"value": _panel(config=config)}
    monkeypatch.setattr(state, "session_secret", lambda: SECRET)
    monkeypatch.setattr(state, "panel_state", lambda draft=False: panel["value"])
    monkeypatch.setattr(state, "weather", lambda config: None)
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    client.cookies.set(routes.TOKEN_COOKIE, TOKEN)
    return client, panel


def test_pocket_tank_saver_mini_app_and_widget(monkeypatch):
    cfg = carthing.normalize_config({
        "idle": {"saver": {"style": "pocket_tank", "pocket_tank": {"time": True}}},
        "pages": [{"name": "Tank", "widgets": [{"id": "pocket_tank", "size": "full"}]}],
    })
    client, _ = _client(monkeypatch, cfg)
    saver = client.get("/v/saver").text
    assert 'data-saver="pocket_tank"' in saver and "data-pt" in saver and 'class="sv-t ' in saver
    home = client.get("/v/home").text
    assert "lay-pocket_tank" in home and "data-pt-tank" in home
    app = client.get("/v/app/pocket_tank").text
    assert 'data-screen="pocket_tank"' in app and "data-pt" in app


def test_pocket_tank_frame_and_touch_need_the_device(monkeypatch):
    client, _ = _client(monkeypatch)
    monkeypatch.setattr(tank, "frame", lambda since=None: (b"PTF1" if since is None else b"PTD1") + b"\x20\x03\xe0\x01" + b"\x00" * 8)
    monkeypatch.setattr(tank, "touch", lambda line: line.startswith("D "))
    monkeypatch.setattr(tank, "sleep", lambda asleep: True)
    monkeypatch.setattr(tank, "ping", lambda: {"ok": True, "fish": 2, "w": 800, "h": 480})
    frame = client.get("/tank/frame")
    assert frame.status_code == 200 and frame.content[:4] == b"PTF1"
    assert client.get("/tank/frame?since=7").content[:4] == b"PTD1"
    assert client.get("/tank/frame?since=-1").status_code == 422
    assert client.get("/tank/status").json()["ok"] is True
    assert client.post("/tank/touch", json={"line": "D 10 20"}).json()["ok"] is True
    assert client.post("/tank/sleep", json={"asleep": False}).json()["ok"] is True
    bare = TestClient(FastAPI())
    bare.app.include_router(routes.router)
    assert bare.get("/tank/frame").status_code == 403


def test_slow_helper_does_not_hold_up_the_panel(monkeypatch):
    """Touch and sleep wait for the helper off the event loop, so other requests are still served."""
    import asyncio
    import threading

    client, _ = _client(monkeypatch)
    loops = []

    def slow(*_):
        try:
            asyncio.get_running_loop()
            loops.append("event loop")
        except RuntimeError:
            loops.append(threading.current_thread().name)
        return True

    monkeypatch.setattr(tank, "touch", slow)
    monkeypatch.setattr(tank, "sleep", slow)
    assert client.post("/tank/touch", json={"line": "D 1 1"}).json()["ok"] is True
    assert client.post("/tank/sleep", json={"asleep": True}).json()["ok"] is True
    assert len(loops) == 2 and "event loop" not in loops


def test_panel_js_tends_the_tank_instead_of_waking():
    from pathlib import Path

    js = (Path(routes.__file__).parent / "static" / "js" / "panel.js").read_text(encoding="utf-8")
    assert "function tankShowing()" in js
    assert "touch.tank = true" in js
    assert 'tankSend("D "' in js
    assert "if (tended)" in js
    assert "tankSleep(!!t.off)" in js
    assert "tankQ.push(line)" in js
    assert "function tankPump()" in js
    assert 'pocket_tank: pocketTankSaver' in js


def test_watcher_does_not_restart_a_stopped_helper(monkeypatch):
    spawned = []
    monkeypatch.setattr(tank, "ping", lambda: {"ok": False})
    monkeypatch.setattr(tank, "_spawn", lambda: spawned.append(1))
    monkeypatch.setattr(tank, "_proc", None)

    class StoppedWhileWaitingForTheLock:
        rounds = 0

        def is_set(self):
            return True

        def wait(self, _s):
            self.rounds += 1
            return self.rounds > 1

    monkeypatch.setattr(tank, "_stop", StoppedWhileWaitingForTheLock())
    tank._watch_loop()
    assert spawned == []
