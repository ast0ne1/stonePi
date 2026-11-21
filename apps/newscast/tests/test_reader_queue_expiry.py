"""Queued papers older than Keep papers on reader drop out of the queue."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Base, SyncTask, User
from app.services import reader_push
from app.services import user_settings
from app.services.briefing import enqueue_sync_file

# Real today: the scheduler and push paths use the Pi's clock.
TODAY = date.today()


def _session() -> Session:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    return Session(engine)


def _user(db: Session, name: str = "adam") -> int:
    user = User(username=name, role="user", active=True)
    db.add(user)
    db.commit()
    return int(user.id)


def _queue_papers(db: Session, uid: int, tmp_path: Path, days: list[date]) -> None:
    for day in days:
        path = tmp_path / f"{uid}-paper" / f"news-{day.isoformat()}.epub"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(day.isoformat().encode())
        enqueue_sync_file(db, path, f"NewsCast {day}.epub", kind="crosspoint", save_path=f"/News/NewsCast {day}.epub", user_id=uid)


def _pending_days(db: Session, uid: int) -> list[str]:
    return sorted(Path(t.file_path).stem[5:] for t in reader_push.pending_crosspoint(db, user_id=uid))


def test_off_keeps_every_queued_paper(tmp_path: Path):
    db = _session()
    uid = _user(db)
    _queue_papers(db, uid, tmp_path, [TODAY - timedelta(days=n) for n in range(10)])
    assert reader_push.expire_stale_queue(db, uid, today=TODAY) == 0
    assert len(reader_push.pending_crosspoint(db, user_id=uid)) == 10


def test_old_papers_expire_with_the_keep_setting(tmp_path: Path, monkeypatch):
    db = _session()
    uid = _user(db)
    monkeypatch.setattr(reader_push, "LIBRARY_DIR", tmp_path / "library")
    _queue_papers(db, uid, tmp_path, [TODAY - timedelta(days=n) for n in range(6)])
    send = tmp_path / "library" / str(uid) / "news-2020-01-01.epub"
    send.parent.mkdir(parents=True)
    send.write_bytes(b"send")
    enqueue_sync_file(db, send, "book.epub", kind="crosspoint", save_path="/News/book.epub", user_id=uid)
    user_settings.set_value(db, uid, "reader_keep_days", "3")

    assert reader_push.expire_stale_queue(db, uid, today=TODAY) == 3
    pending = reader_push.pending_crosspoint(db, user_id=uid)
    assert sorted(Path(t.file_path).name for t in pending) == [
        "news-2020-01-01.epub",  # a queued Send file stays, however old its name looks
        *(f"news-{(TODAY - timedelta(days=n)).isoformat()}.epub" for n in (2, 1, 0)),
    ]
    expired = db.query(SyncTask).filter(SyncTask.status == "expired").all()
    assert len(expired) == 3
    assert all(t.completed_at is not None and "3 days" in (t.error_message or "") for t in expired)
    # They show under recent activity, not as failures.
    recent = reader_push.recent_items(db, user_id=uid)
    assert {item["state"] for item in recent} == {"expired"}
    assert recent[0]["status_label"].startswith("Removed from the queue")


def test_the_two_day_minimum_always_keeps_yesterday(tmp_path: Path, monkeypatch):
    db = _session()
    uid = _user(db)
    _queue_papers(db, uid, tmp_path, [TODAY, TODAY - timedelta(days=1), TODAY - timedelta(days=2)])
    user_settings.set_value(db, uid, "reader_keep_days", "2")
    assert reader_push.expire_stale_queue(db, uid, today=TODAY) == 1
    assert _pending_days(db, uid) == [(TODAY - timedelta(days=1)).isoformat(), TODAY.isoformat()]


def test_a_paper_being_sent_is_left_alone(tmp_path: Path):
    db = _session()
    uid = _user(db)
    _queue_papers(db, uid, tmp_path, [TODAY - timedelta(days=9)])
    user_settings.set_value(db, uid, "reader_keep_days", "3")
    task = reader_push.pending_crosspoint(db, user_id=uid)[0]
    reader_push._sending.add(task.task_id)
    try:
        assert reader_push.expire_stale_queue(db, uid, today=TODAY) == 0
    finally:
        reader_push._sending.discard(task.task_id)


def test_scheduler_tidies_every_account_even_without_auto_push(tmp_path: Path, monkeypatch):
    db = _session()
    a, b = _user(db, "adam"), _user(db, "bea")
    for uid in (a, b):
        _queue_papers(db, uid, tmp_path, [TODAY - timedelta(days=n) for n in (0, 5)])
    user_settings.set_value(db, a, "reader_keep_days", "3")
    monkeypatch.setattr(reader_push, "_last_expire_run", None)
    now = datetime.now(timezone.utc)
    reader_push.auto_push(db, now=now)  # neither account has auto-push on
    assert len(reader_push.pending_crosspoint(db, user_id=a)) == 1
    assert len(reader_push.pending_crosspoint(db, user_id=b)) == 2  # Keep papers is Off for Bea
    # Throttled: another tick within ten minutes doesn't scan again.
    _queue_papers(db, a, tmp_path / "again", [TODAY - timedelta(days=7)])
    reader_push.auto_push(db, now=now + timedelta(minutes=5))
    assert len(reader_push.pending_crosspoint(db, user_id=a)) == 2
    reader_push.auto_push(db, now=now + timedelta(minutes=11))
    assert len(reader_push.pending_crosspoint(db, user_id=a)) == 1


def test_push_drops_old_papers_before_uploading(tmp_path: Path, monkeypatch):
    db = _session()
    uid = _user(db)
    _queue_papers(db, uid, tmp_path, [TODAY - timedelta(days=8)])
    user_settings.set_value(db, uid, "reader_keep_days", "7")
    monkeypatch.setattr(reader_push, "reader_reachable", lambda *a, **k: False)
    result = reader_push.flush_pending(db, user_id=uid)
    assert result["pending"] == 0
