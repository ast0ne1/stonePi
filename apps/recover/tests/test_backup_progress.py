"""During a backup Recover shows a waiting page and won't restart, stop, restore or reboot (B22)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

import app.main as recover
from tests.test_home import make_client  # noqa: F401  (fixture)


@pytest.fixture
def mark(tmp_path, monkeypatch):
    path = tmp_path / "backup.running"
    (tmp_path / "proc" / "4242").mkdir(parents=True)
    monkeypatch.setattr(recover, "BACKUP_MARK", path)
    monkeypatch.setattr(recover, "PROC_DIR", tmp_path / "proc")

    def write(age=10, pid=4242):
        path.write_text(f"STARTED={int(time.time()) - age}\nPID={pid}\nKIND=local\n", encoding="utf-8")
        return path

    return write


def test_marker_needs_a_live_process_and_a_recent_start(mark):
    assert recover._backup_running() is False
    path = mark()
    assert recover._backup_running() is True
    mark(pid=9999)
    assert recover._backup_running() is False
    mark(age=recover.BACKUP_MAX_SECONDS + 1)
    assert recover._backup_running() is False
    path.write_text("garbage", encoding="utf-8")
    assert recover._backup_running() is False


def test_visitors_wait_without_signing_in(mark):
    client = TestClient(recover.app)
    resp = client.get("/backup-progress", follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["location"] == "./"
    assert client.get("/backup-status").json() == {"running": False}
    mark()
    resp = client.get("/backup-progress", follow_redirects=False)
    assert resp.status_code == 200 and "Backup in progress" in resp.text
    assert client.get("/backup-status").json()["running"] is True


def test_home_says_paused_and_blocks_actions(mark, make_client, monkeypatch):  # noqa: F811
    stopped = {"stonepi-newscast": ("inactive", "enabled"), "stonepi-dashboard": ("inactive", "enabled")}
    client = make_client(stopped, snapshots=[{"path": "/x", "name": "snap", "kind": "local", "status": "ok"}])
    mark()
    page = client.get("/").text
    assert "Backup in progress" in page and "Paused for backup" in page
    assert "attention" not in page.lower().split("<h2>services")[0]
    assert "disabled" in page
    ran = []
    monkeypatch.setattr(recover, "_run", lambda cmd, timeout=30: ran.append(cmd) or (0, ""))
    token = client.cookies.get(recover.CSRF_COOKIE)
    for url, data in (
        ("/action", {"op": "restart", "unit": "stonepi-newscast"}),
        ("/action", {"op": "stop", "unit": "stonepi-newscast"}),
        ("/action", {"op": "reboot"}),
        ("/restore", {"path": "/var/backups/stonepi/current"}),
    ):
        resp = client.post(url, data={**data, "csrf_token": token}, follow_redirects=False)
        assert "backup+is+running" in resp.headers["location"], (url, data)
    assert ran == []


def test_a_failed_service_still_needs_attention_during_a_backup(mark, make_client):  # noqa: F811
    client = make_client({"stonepi-auth": ("failed", "enabled")})
    mark()
    assert "1 service needs attention" in client.get("/").text


def test_buttons_work_without_a_backup(mark, make_client):  # noqa: F811
    page = make_client({"stonepi-newscast": ("inactive", "enabled")}).get("/").text
    assert " disabled" not in page and "1 service needs attention" in page


def test_progress_follows_the_last_pause(mark, tmp_path, monkeypatch):
    pause = tmp_path / "pause.txt"
    monkeypatch.setattr(recover, "BACKUP_PAUSE_FILE", pause)
    path = mark(age=60)
    path.write_text(path.read_text(encoding="utf-8") + "STEP=data\n", encoding="utf-8")
    assert recover._backup_progress()["step"] == "Copying app data"
    assert 44 <= recover._backup_progress()["percent"] <= 47  # 60 of the default 120 s
    pause.write_text("SECONDS=100\n", encoding="utf-8")
    assert 53 <= recover._backup_progress()["percent"] <= 56
    mark(age=1500)  # far past the estimate: never claims to be done
    assert 90 < recover._backup_progress()["percent"] < 99
    pause.write_text("junk", encoding="utf-8")
    assert recover._backup_progress()["running"] is True


def test_whoever_started_the_backup_goes_back_to_the_backup_page(mark):
    mark()
    client = TestClient(recover.app)
    assert 'data-backup-wait="http://testserver/"' in client.get("/backup-progress").text
    client.cookies.set("stonepi_backup_started", "1")
    assert 'data-backup-wait="http://testserver/settings?tab=backup"' in client.get("/backup-progress").text
