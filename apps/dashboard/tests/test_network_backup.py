"""Settings → Backup: Local / USB / Network cards and the Network set-up (F26)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import stonepi_watch
from fastapi.testclient import TestClient
from stonepi_auth.session import PlatformUser

from app import routes, services, system_health
from app.main import app

ADMIN = PlatformUser(user_id="1", username="admin", display_name="Admin", is_admin=True, apps=[])

STATUS_OUT = """NETWORK_ENABLED=1
NETWORK_PROTOCOL=smb
NETWORK_HOST=proxmox.home
NETWORK_PORT=
NETWORK_SHARE=backups
NETWORK_PATH=stonepi
NETWORK_SMB_VERSION=3.0
NETWORK_ENCRYPT=0
NETWORK_KEEP_COUNT=4
NETWORK_KEEP_DAYS=0
SMB_CREDENTIALS=1
NETWORK_SFTP_USER=
SFTP_KEY=0
HOST_TRUSTED=0
USB_FRESH_MAX_HOURS=24
RUNNING=0
LAST_STATUS=ok
LAST_RESULT=already_sent
"""


def _now(delta_days: float = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=delta_days)).isoformat()


@pytest.fixture()
def helper(monkeypatch):
    """Fake root helper: records calls, answers per command."""
    calls: list = []
    answers: dict = {"network-status": (0, STATUS_OUT)}

    def run(args, timeout=120, stdin=None):
        calls.append({"args": list(args), "stdin": stdin})
        return answers.get(args[0], (0, ""))

    monkeypatch.setattr(services, "_helper_run", run)
    monkeypatch.setattr(routes, "_user_or_login", lambda request, **kw: (ADMIN, None))
    monkeypatch.setattr(routes, "_require_csrf", lambda request, form: True)
    routes._backup_tab_cache["data"] = None
    routes._network_test_cache["data"] = None
    return calls, answers


# --- form validation -----------------------------------------------------------------

def test_smb_settings_become_helper_args():
    args, err = services.validate_network_settings(
        {"protocol": "smb", "host": "192.168.0.10", "share": "backups", "path": "/stonepi/",
         "smb_version": "3.0", "keep_count": "4", "keep_days": "0"}
    )
    assert err == ""
    assert "NETWORK_HOST=192.168.0.10" in args
    assert "NETWORK_SHARE=backups" in args
    assert "NETWORK_PATH=stonepi" in args
    assert "NETWORK_ENCRYPT=0" in args


def test_sftp_needs_a_username():
    _, err = services.validate_network_settings({"protocol": "sftp", "host": "nas", "keep_count": "4"})
    assert "username" in err.lower()
    args, err = services.validate_network_settings(
        {"protocol": "sftp", "host": "nas", "sftp_user": "pi-backup", "keep_count": "4", "encrypt": "1"}
    )
    assert err == "" and "NETWORK_SFTP_USER=pi-backup" in args and "NETWORK_ENCRYPT=1" in args


@pytest.mark.parametrize(
    "form",
    [
        {"protocol": "smb", "host": "a;b", "share": "x"},
        {"protocol": "smb", "host": "-oProxyCommand=x", "share": "x"},
        {"protocol": "smb", "host": "nas", "share": "x$(id)"},
        {"protocol": "smb", "host": "nas", "share": "x", "path": "../etc"},
        {"protocol": "smb", "host": "nas", "share": "x", "port": "70000"},
        {"protocol": "smb", "host": "nas", "share": "x", "keep_count": "0"},
        {"protocol": "ftp", "host": "nas"},
    ],
)
def test_bad_settings_are_refused(form):
    args, err = services.validate_network_settings(form)
    assert err and args == []


# --- routes --------------------------------------------------------------------------

def test_save_sends_password_on_stdin_only(helper):
    calls, _ = helper
    resp = TestClient(app).post(
        "/settings/backup/network/save",
        data={"protocol": "smb", "host": "proxmox.home", "share": "backups", "path": "stonepi",
              "smb_version": "3.0", "keep_count": "4", "keep_days": "0",
              "smb_user": "pi", "smb_password": "s3cret-pass"},
        follow_redirects=False,
    )
    assert resp.status_code == 303 and "msg=" in resp.headers["location"]
    cred = [c for c in calls if c["args"][0] == "network-smb-cred-set"]
    assert cred and cred[0]["stdin"] == "pi\ns3cret-pass\n\n"
    assert all("s3cret-pass" not in " ".join(c["args"]) for c in calls)


def test_save_refuses_username_without_password_when_none_saved(helper):
    calls, answers = helper
    answers["network-status"] = (0, STATUS_OUT.replace("SMB_CREDENTIALS=1", "SMB_CREDENTIALS=0"))
    resp = TestClient(app).post(
        "/settings/backup/network/save",
        data={"protocol": "smb", "host": "nas", "share": "b", "keep_count": "4", "smb_user": "pi"},
        follow_redirects=False,
    )
    assert "err=" in resp.headers["location"]
    assert not [c for c in calls if c["args"][0] == "network-config"]


def test_turning_on_needs_local_schedule(helper, monkeypatch):
    calls, _ = helper
    monkeypatch.setattr(services, "local_backup_schedule", lambda: {"enabled": 0, "conf_enabled": "0"})
    resp = TestClient(app).post("/settings/backup/network/enable", data={"enabled": "1"}, follow_redirects=False)
    assert "err=" in resp.headers["location"] and "Local" in resp.headers["location"]
    assert not [c for c in calls if c["args"][0] == "network-config"]


def test_turning_on_with_local_on(helper, monkeypatch):
    calls, _ = helper
    monkeypatch.setattr(services, "local_backup_schedule", lambda: {"enabled": 1, "conf_enabled": "1"})
    resp = TestClient(app).post("/settings/backup/network/enable", data={"enabled": "1"}, follow_redirects=False)
    assert "msg=" in resp.headers["location"]
    assert {"args": ["network-config", "NETWORK_ENABLED=1"], "stdin": None} in calls


def test_send_again_forces(helper):
    calls, _ = helper
    TestClient(app).post("/settings/backup/network/send", data={"force": "1"}, follow_redirects=False)
    assert calls[-1]["args"] == ["backup-now", "network", "--force"]


def test_trust_refuses_a_non_fingerprint(helper):
    calls, _ = helper
    resp = TestClient(app).post("/settings/backup/network/trust", data={"fingerprint": "rm -rf /"},
                                follow_redirects=False)
    assert "err=" in resp.headers["location"]
    assert not [c for c in calls if c["args"][0] == "network-trust-host"]


def test_test_connection_keeps_fingerprints_for_the_page(helper):
    _, answers = helper
    answers["network-test"] = (1, "need_trust=1\nfingerprint=SHA256:abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG (ED25519)\n"
                                  "ok=0\nreason=Confirm the host key\n")
    TestClient(app).post("/settings/backup/network/test", follow_redirects=False)
    result = routes._network_test_result()
    assert result and result["need_trust"] and result["fingerprints"][0].startswith("SHA256:abc")


def test_usb_setting_only_takes_listed_ages(helper):
    calls, _ = helper
    resp = TestClient(app).post("/settings/backup/usb", data={"fresh_hours": "5"}, follow_redirects=False)
    assert "err=" in resp.headers["location"]
    TestClient(app).post("/settings/backup/usb", data={"fresh_hours": "168"}, follow_redirects=False)
    assert calls[-1]["args"] == ["usb-config", "USB_FRESH_MAX_HOURS=168"]


def test_network_restore_checks_the_name(helper, monkeypatch):
    started = []
    monkeypatch.setattr(routes.jobs, "start_job", lambda kind, fn: started.append(kind) or "job1")
    resp = TestClient(app).post("/settings/backup/restore", data={"network_name": "../../etc/passwd"},
                                follow_redirects=False)
    assert "err=" in resp.headers["location"] and not started
    resp = TestClient(app).post("/settings/backup/restore",
                                data={"network_name": "stonepi-stonepi-2026-11-29_0331.tar.zst"},
                                follow_redirects=False)
    assert started == ["backup_restore"]


def test_check_a_network_copy(helper, monkeypatch):
    calls, answers = helper
    jobs_run = {}
    monkeypatch.setattr(routes.jobs, "start_job", lambda kind, fn: jobs_run.update({kind: fn}) or "job1")
    resp = TestClient(app).post("/settings/backup/drill", data={"network_name": "../../etc/passwd"},
                                follow_redirects=False)
    assert "err=" in resp.headers["location"] and not jobs_run
    name = "stonepi-stonepi-2026-11-29_0331.tar.zst"
    TestClient(app).post("/settings/backup/drill", data={"network_name": name}, follow_redirects=False)
    answers["drill-network"] = (1, "OK: 8 databases open\nFAIL: Vault secrets don't open\n=== Drill failed ===")
    with pytest.raises(RuntimeError, match="^FAIL: Vault secrets don't open$"):
        jobs_run["backup_drill"]()
    assert calls[-1]["args"] == ["drill-network", name]
    # Without a name: the newest local or USB backup, as before.
    TestClient(app).post("/settings/backup/drill", data={}, follow_redirects=False)
    jobs_run["backup_drill"]()
    assert calls[-1]["args"] == ["drill"]


def test_check_result_shows_on_the_page(helper, monkeypatch):
    _, answers = helper
    job = {"id": "job1", "kind": "backup_drill", "status": "running", "message": "", "started_at": None, "finished_at": None}
    started = []
    monkeypatch.setattr(routes, "_last_check", {})
    monkeypatch.setattr(routes.jobs, "start_job", lambda kind, fn: started.append(kind) or "job1")
    monkeypatch.setattr(routes.jobs, "get_job", lambda job_id: job if job_id == "job1" else None)
    name = "stonepi-stonepi-2026-11-29_0331.tar.zst"
    client = TestClient(app)
    assert routes._check_view() is None
    client.post("/settings/backup/drill", data={"network_name": name}, follow_redirects=False)
    page = client.get("/settings?tab=backup").text
    assert f"Checking {name}" in page and 'data-state="running"' in page
    # One at a time.
    resp = client.post("/settings/backup/drill", data={}, follow_redirects=False)
    assert "already+running" in resp.headers["location"] and len(started) == 1
    job["status"] = "ok"
    check = client.get("/settings/backup/job-status?id=job1").json()["check"]
    assert check["state"] == "ok" and check["text"].startswith(f"Passed: {name}")
    job.update(status="error", message="FAIL: Vault secrets don't open\nFAIL: missing applications/")
    check = client.get("/settings/backup/job-status?id=job1").json()["check"]
    assert check["state"] == "bad" and check["text"].endswith("Vault secrets don't open; missing applications/")
    assert "Failed:" in client.get("/settings?tab=backup").text


def test_run_now_marks_the_browser_that_started_it(helper):
    _, answers = helper
    resp = TestClient(app).post("/settings/backup/run-local", follow_redirects=False)
    assert "stonepi_backup_started=1" in resp.headers["set-cookie"]
    answers["backup-now"] = (1, "no")
    resp = TestClient(app).post("/settings/backup/run-local", follow_redirects=False)
    assert "err=" in resp.headers["location"] and "set-cookie" not in resp.headers


def test_network_settings_fold_away_once_set_up(helper):
    _, answers = helper
    client = TestClient(app)
    folded, unfolded = '<details class="net-settings">', '<details class="net-settings" open>'
    page = client.get("/settings?tab=backup").text
    assert folded in page and "The newest 4 copies" in page and "proxmox.home · backups/stonepi" in page
    # A refused save opens the form again.
    resp = client.post("/settings/backup/network/save", data={"protocol": "smb", "host": "bad host"}, follow_redirects=False)
    assert "err=" in resp.headers["location"] and resp.headers["location"].endswith("&net=edit#network")
    assert unfolded in client.get("/settings?tab=backup&net=edit").text
    # Nothing saved yet, or the sign-in is missing: open, and no summary.
    for old, new in (("NETWORK_HOST=proxmox.home", "NETWORK_HOST="), ("SMB_CREDENTIALS=1", "SMB_CREDENTIALS=0")):
        answers["network-status"] = (0, STATUS_OUT.replace(old, new))
        routes._backup_tab_cache["data"] = None
        page = client.get("/settings?tab=backup").text
        assert unfolded in page and "The newest 4 copies" not in page


# --- cards -----------------------------------------------------------------------------

def test_cards_have_the_same_shape_and_show_up_to_date():
    extra = {
        "backup": {
            "local": {"status": "ok", "timestamp": _now(1), "size": "1.2G"},
            "usb": {"status": "ok", "timestamp": _now(2), "source": "copied", "source_timestamp": _now(3)},
            "network": {"status": "ok", "result": "already_sent", "timestamp": _now(1), "checked_at": _now(0),
                        "destination": "smb://proxmox.home/backups/stonepi/stonepi", "size": "800M", "kept": "3"},
        },
        "network": {"enabled": True, "host": "proxmox.home", "keep_count": 4},
        "backup_schedule": {"enabled": 1, "cadence": "weekly", "weekday": "Sun", "time": "03:30"},
    }
    cards = routes._backup_cards(extra)
    assert [c["id"] for c in cards] == ["local", "usb", "network"]
    assert all({"title", "state", "state_label", "lines"} <= set(c) for c in cards)
    net = cards[2]
    assert net["state_label"] == "Up to date" and net["already_sent"]
    assert any("checked" in line["text"] for line in net["lines"])
    assert any("Copied the local backup" in line["text"] for line in cards[1]["lines"])


def test_network_card_is_off_when_disabled():
    cards = routes._backup_cards({"backup": {}, "network": {"enabled": False, "host": ""}, "backup_schedule": {}})
    assert cards[2]["state_label"] == "Off" and not cards[2]["already_sent"]


def test_failed_network_card_says_local_is_fine():
    cards = routes._backup_cards({
        "backup": {"network": {"status": "failed", "timestamp": _now(0), "reason": "Couldn't reach proxmox.home"}},
        "network": {"enabled": True, "host": "proxmox.home"},
        "backup_schedule": {},
    })
    assert cards[2]["state"] == "bad"
    assert any("local backup is fine" in line["text"] for line in cards[2]["lines"])


def test_backup_tab_renders(helper, monkeypatch):
    monkeypatch.setattr(services, "backup_info", lambda: {
        "local": {"status": "ok", "timestamp": _now(1)}, "usb": {"status": "none"},
        "network": {"status": "ok", "result": "already_sent", "timestamp": _now(1), "checked_at": _now(0)},
    })
    resp = TestClient(app).get("/settings?tab=backup")
    assert resp.status_code == 200
    body = resp.text
    assert 'id="dest-local"' in body and 'id="dest-usb"' in body and 'id="dest-network"' in body
    assert "Send again" in body
    assert 'id="net-proto-smb"' in body


# --- health and alerts ---------------------------------------------------------------

def test_network_reasons():
    assert stonepi_watch.network_backup_reasons({"network": {"enabled": False, "status": "failed"}}) == []
    assert stonepi_watch.network_backup_reasons({"network": {"enabled": True, "status": "failed"}}) == [
        ("attention", "Network backup failed")
    ]
    fresh = {"enabled": True, "status": "ok", "timestamp": _now(20), "checked_at": _now(1), "max_age_days": 9}
    assert stonepi_watch.network_backup_reasons({"network": fresh}) == []
    stale = {"enabled": True, "status": "ok", "timestamp": _now(20), "checked_at": _now(12), "max_age_days": 9}
    assert stonepi_watch.network_backup_reasons({"network": stale}) == [("attention", "Network backup 12d old")]


def _sent(monkeypatch):
    import stonepi_contracts

    sent = []
    monkeypatch.setattr(stonepi_contracts, "emit_event", lambda ev: sent.append(ev) or True)
    return sent


def test_failed_network_backup_alerts_admins_once_per_stamp(monkeypatch):
    sent = _sent(monkeypatch)
    stamp = _now(0)
    system_health.maybe_emit_network_backup(
        {"network": {"enabled": True, "status": "failed", "timestamp": stamp, "reason": "Share is full"}}
    )
    assert sent[0]["id"] == "system.network_backup_failed"
    assert sent[0]["audience"] == "admin" and stamp in sent[0]["dedupe_key"]
    assert "local backup is fine" in sent[0]["summary"]


def test_no_alert_for_checks_old_stamps_or_off(monkeypatch):
    sent = _sent(monkeypatch)
    system_health.maybe_emit_network_backup(
        {"network": {"enabled": True, "status": "ok", "result": "already_sent", "timestamp": _now(0)}})
    system_health.maybe_emit_network_backup(
        {"network": {"enabled": True, "status": "failed", "timestamp": _now(5)}})
    system_health.maybe_emit_network_backup(
        {"network": {"enabled": False, "status": "failed", "timestamp": _now(0)}})
    assert sent == []
    system_health.maybe_emit_network_backup(
        {"network": {"enabled": True, "status": "ok", "result": "sent", "timestamp": _now(0), "size": "800M"}})
    assert sent and sent[0]["id"] == "system.network_backup_sent"


def test_same_stamp_is_posted_once(monkeypatch):
    sent = _sent(monkeypatch)
    backup = {"network": {"enabled": True, "status": "failed", "timestamp": _now(0), "reason": "x"}}
    system_health.maybe_emit_network_backup(backup)
    system_health.maybe_emit_network_backup(backup)
    assert len(sent) == 1


def test_restore_result_is_shown(helper):
    _, answers = helper
    answers["network-status"] = (0, STATUS_OUT + "RESTORE_STATUS=failed\nRESTORE_NAME=stonepi-stonepi-2026-11-29_0331.tar.zst\n"
                                              "RESTORE_REASON=Checksum didn't match after download; not restoring\n")
    status = services.network_backup_status()
    assert status["restore"]["status"] == "failed"
    body = TestClient(app).get("/settings?tab=backup").text
    assert "Last restore from the share" in body and "Checksum didn" in body


def test_snapshot_restore_starts_its_own_unit(helper, monkeypatch):
    calls, _ = helper
    ran = []
    monkeypatch.setattr(routes.jobs, "start_job", lambda kind, fn: ran.append(fn()) or "job1")
    resp = TestClient(app).post("/settings/backup/restore", data={"path": "/var/backups/stonepi/current"},
                                follow_redirects=False)
    assert resp.status_code == 303 and "msg=" in resp.headers["location"]
    assert calls[-1]["args"] == ["restore-start", "/var/backups/stonepi/current"]


def test_snapshot_restore_refuses_dotdot(helper, monkeypatch):
    started = []
    monkeypatch.setattr(routes.jobs, "start_job", lambda kind, fn: started.append(kind) or "job1")
    resp = TestClient(app).post("/settings/backup/restore",
                                data={"path": "/mnt/stonepi-backup/RaspberryPi-Backup/../../../etc"},
                                follow_redirects=False)
    assert "err=" in resp.headers["location"] and not started


def test_last_restore_is_shown(helper, monkeypatch):
    monkeypatch.setattr(services, "restore_status", lambda: {
        "status": "failed", "path": "/var/backups/stonepi/current", "timestamp": "2026-12-02T10:00:00+01:00",
        "reason": "stonepi-restore failed; see journalctl -u stonepi-restore-job"})
    body = TestClient(app).get("/settings?tab=backup").text
    assert "Last restore:" in body and "stonepi-restore-job" in body


def test_events_are_in_the_catalog():
    from stonepi_contracts.catalog import event_type

    assert event_type("system.network_backup_failed") is not None
    assert event_type("system.network_backup_sent") is not None
