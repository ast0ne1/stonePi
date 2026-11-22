"""Ripple GET /api/display for Pixel World / Status (safe fields only)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db, local, notify, routes


def _client(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(routes, "_session_secret", lambda: "ripple-secret")
    monkeypatch.setattr(notify, "display_status", lambda secret: [])
    monkeypatch.setattr(local, "get_place", lambda which: None)
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app)


def test_plain_display_shape(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    db.create_post(author_id="u", author_name="Jo", body="Hello family", show_on_display=True)
    body = client.get("/api/display").json()
    assert body["ok"] is True
    assert body["queued"] == 1 and body["outbox"] == 1
    assert "detail" in body and "faraway" in body and "notes" in body
    assert "delivery_failed" in body
    # Never leak post body / photos
    dumped = str(body)
    assert "Hello family" not in dumped


def test_items_adds_card_without_captions(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(
        local,
        "get_place",
        lambda which: {"name": "Lisbon", "tz": "Europe/Lisbon", "lat": 1.0, "lon": 1.0, "label": "Lisbon"}
        if which == "family"
        else None,
    )
    body = client.get("/api/display", params={"items": 4}).json()
    assert body["queued"] == 0
    assert "card" in body and "items" in body and body["refresh_s"] == 300
    assert body["faraway"] and body["faraway"][0]["city"] == "Lisbon"
    assert body["card"]["headline"] == "Lisbon"
