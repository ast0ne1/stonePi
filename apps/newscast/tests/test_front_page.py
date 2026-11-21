"""Front page view (F25): paper JSON at publish, layout, the three sources, boxes, settings."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import auth
from app.config import env
from app.db import get_db
from app.models import Base, Feed, Story, SyncTask, User
from app.routers import ui
from app.services import front_boxes, front_page, passwords
from app.services import user_settings as user_settings_service
from app.services.briefing import dated_briefing_path, prune_old_briefings, publish_daily_briefing, read_paper_json
from app.services.front_page import FrontStory, build_layout
from stonepi_auth.session import COOKIE_NAME, encode_session
from tests.csrf_helpers import with_csrf

SECRET = "nc-front-secret"
ALICE = "a11ce000-0000-4000-8000-0000000000f1"
BOB = "b0b00000-0000-4000-8000-0000000000f2"


def _story(user_id: int, n: int, *, importance: int = 3, minutes_ago: int = 0, source: str = "BBC", **kw) -> Story:
    when = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago + n)
    return Story(
        user_id=user_id,
        title=kw.pop("title", f"Story {user_id}-{n}"),
        summary=kw.pop("summary", f"First sentence of story {n}. Second sentence follows. A third one."),
        source_name=source,
        canonical_url=f"https://example.com/{user_id}/{n}",
        content_hash=f"h{user_id}-{n}",
        cluster_key=f"k{user_id}-{n}",
        published_at=when,
        created_at=when,
        importance=importance,
        **kw,
    )


@pytest.fixture
def world(tmp_path: Path, monkeypatch):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine)
    alice = User(auth_user_id=ALICE, username="alice", password=passwords.hash_password("a"), role="admin")
    bob = User(auth_user_id=BOB, username="bob", password=passwords.hash_password("b"), role="user")
    db.add_all([alice, bob])
    db.commit()
    db.add_all(
        [
            Feed(user_id=alice.id, name="BBC", url="https://example.com/bbc.xml", enabled=True, type="rss", category="news"),
            Feed(user_id=alice.id, name="Wired", url="https://example.com/w.xml", enabled=True, type="rss", category="technology"),
            Feed(user_id=bob.id, name="BBC", url="https://example.com/bbc.xml", enabled=True, type="rss", category="news"),
        ]
    )
    db.commit()
    monkeypatch.setattr("app.services.briefing.BRIEFING_DIR", tmp_path)
    monkeypatch.setattr("app.services.ntfy.notify", lambda *a, **k: None)
    monkeypatch.setattr(auth, "_platform_session_secret", lambda: SECRET)
    monkeypatch.setattr(env, "stonepi_session_secret", SECRET)
    monkeypatch.setattr(ui, "bell_context", lambda user, **kw: {"show": False, "dot": False, "url": ""})
    monkeypatch.setattr("app.services.favicon.capture_for_feed_async", lambda *_a, **_k: None)
    # Boxes would call other apps on loopback; tests swap in their own answers.
    monkeypatch.setattr(front_boxes, "call_app", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(ui.router)

    def override():
        yield db

    app.dependency_overrides[get_db] = override

    def client_for(auth_id: str, username: str, is_admin: bool, apps: list[str] | None = None) -> TestClient:
        client = with_csrf(TestClient(app, follow_redirects=False))
        client.cookies.set(
            COOKIE_NAME,
            encode_session(
                secret=SECRET, user_id=auth_id, username=username, display_name=username, is_admin=is_admin,
                apps=apps or ["newscast"], session_id=username, permissions={"newscast": {}},
            ),
        )
        return client

    yield {
        "db": db,
        "alice_id": alice.id,
        "bob_id": bob.id,
        "alice": client_for(ALICE, "alice", True, ["newscast", "eventtrakr"]),
        "bob": client_for(BOB, "bob", False),
        "client_for": client_for,
    }
    db.close()


# ── Step 1: the paper's story list is stored when it publishes ───────────────────────


def test_publish_writes_paper_json_matching_its_stories(world):
    db, uid = world["db"], world["alice_id"]
    db.add_all([_story(uid, 1, importance=5), _story(uid, 2, importance=3, source="Wired")])
    db.commit()
    publish_daily_briefing(db, user_id=uid)
    today = datetime.now().date()
    path = dated_briefing_path(today, "json", user_id=uid)
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["paper_date"] == today.isoformat()
    assert data["paper_title"] and data["date_label"] and data["paper_id"] and data["published_at"]
    titles = {s["title"] for s in data["stories"]}
    assert titles == {"Story 1-1", "Story 1-2"}
    by_title = {s["title"]: s for s in data["stories"]}
    assert by_title["Story 1-1"]["importance"] == 5
    assert by_title["Story 1-2"]["importance"] == 3
    assert by_title["Story 1-2"]["category"] == "technology"
    assert set(by_title["Story 1-1"]) >= {"id", "summary", "source", "url", "image_url", "published_at", "category_label"}
    assert read_paper_json(today, user_id=uid) == data


def test_old_paper_json_is_pruned_with_its_epub(world, tmp_path: Path):
    uid = world["alice_id"]
    root = tmp_path / str(uid)
    root.mkdir(parents=True, exist_ok=True)
    for offset in range(9):
        day = date(2026, 11, 1) + timedelta(days=offset)
        for suffix in ("epub", "txt", "json"):
            (root / f"news-{day.isoformat()}.{suffix}").write_text("x", encoding="utf-8")
    prune_old_briefings(keep=7, user_id=uid)
    assert not (root / "news-2026-11-01.json").exists()
    assert not (root / "news-2026-11-02.json").exists()
    assert (root / "news-2026-11-03.json").exists()


# ── Layout ───────────────────────────────────────────────────────────────────────────


def _row(n: int, importance: int, *, category: str = "news", photo: bool = False, minutes_ago: int = 0) -> FrontStory:
    return FrontStory(
        id=n,
        title=f"T{n}",
        summary="One. Two.",
        source="S",
        category=category,
        category_label=category.title(),
        importance=importance,
        image_url="https://example.com/p.jpg" if photo else "",
        published_at=datetime(2026, 11, 21, 12, tzinfo=timezone.utc) - timedelta(minutes=minutes_ago),
    )


def test_layout_fills_lead_rail_band_sections_and_briefs():
    rows = [
        _row(1, 3, minutes_ago=1),
        _row(2, 5, minutes_ago=50),
        _row(3, 4, minutes_ago=2),
        _row(4, 4, minutes_ago=3),
        _row(5, 3, photo=True, minutes_ago=30),
        _row(6, 3, minutes_ago=4),
        _row(7, 3, category="technology", minutes_ago=5),
        _row(8, 2, category="technology", minutes_ago=6),
        _row(9, 1, minutes_ago=7),
        _row(10, 3, category="sport", minutes_ago=8),
    ]
    layout = build_layout(rows)
    assert layout.lead.id == 2  # importance first, however old
    assert [s.id for s in layout.rail] == [3, 4]
    assert [s.id for s in layout.band] == [5, 1, 6]  # a photo wins a tie, then newest
    sections = {s.key: s for s in layout.sections}
    assert [s.key for s in layout.sections] == ["news", "technology", "sport"]  # the Briefing's order
    assert [s.id for s in sections["technology"].stories] == [7]
    assert [s.id for s in sections["technology"].briefs] == [8]
    assert [s.id for s in sections["news"].briefs] == [9]
    assert layout.count == 10
    # Deterministic: the same input gives the same page.
    again = build_layout(list(reversed(rows)))
    assert [s.id for s in again.rail] == [3, 4] and again.lead.id == 2


def test_layout_quiet_day_and_given_lead():
    rows = [_row(1, 2), _row(2, 3), _row(3, 1)]
    layout = build_layout(rows)
    assert layout.lead.id == 2
    assert {s.id for s in layout.rail} == {1, 3}  # the rail is topped up rather than empty
    assert layout.band == [] and layout.sections == []
    pinned = build_layout(rows, lead=rows[2])
    assert pinned.lead.id == 3
    assert build_layout([]).empty


def test_standfirst_and_dates():
    assert front_page.split_standfirst("<p>Hello there. And more here.</p>") == ("Hello there.", "And more here.")
    assert front_page.long_date(date(2026, 11, 1)) == "Sunday 1 November 2026"
    assert front_page.date_range(date(2026, 11, 15), date(2026, 11, 21)) == "15 – 21 November 2026"
    assert front_page.date_range(date(2026, 10, 28), date(2026, 11, 3)) == "28 October – 3 November 2026"


# ── Step 2–3: the route ──────────────────────────────────────────────────────────────


def test_each_source_renders_and_members_see_only_their_own(world):
    db, a, b = world["db"], world["alice_id"], world["bob_id"]
    db.add_all(
        [
            _story(a, 1, importance=5, title="Alice lead"),
            _story(a, 2, importance=1, title="Alice low"),
            _story(b, 1, importance=4, title="Bob only"),
        ]
    )
    db.commit()
    page = world["alice"].get("/paper?source=live")
    assert page.status_code == 200
    assert "Alice lead" in page.text and "Alice low" in page.text
    assert "Bob only" not in page.text
    assert 'class="fp-dateline"' in page.text
    assert front_page.long_date(datetime.now().date()) in page.text
    briefing = world["alice"].get("/paper?source=briefing")
    assert briefing.status_code == 200 and "Alice lead" in briefing.text
    bob = world["bob"].get("/paper?source=live")
    assert "Bob only" in bob.text and "Alice lead" not in bob.text


def test_live_ignores_the_briefing_importance_floor(world, monkeypatch):
    db, a = world["db"], world["alice_id"]
    db.add_all([_story(a, 1, importance=5, title="Big"), _story(a, 2, importance=1, title="Tiny")])
    db.commit()
    monkeypatch.setattr("app.services.settings.briefing_min_importance", lambda _db: 3)
    assert "Tiny" in world["alice"].get("/paper?source=live").text
    assert "Tiny" not in world["alice"].get("/paper?source=briefing").text


def test_empty_day_says_so(world):
    page = world["alice"].get("/paper?source=live&day=yesterday")
    assert page.status_code == 200
    assert "Nothing from yesterday" in page.text


def test_last_source_is_remembered(world):
    world["alice"].get("/paper?source=live")
    assert user_settings_service.get_value(world["db"], world["alice_id"], "front_source") == "live"
    page = world["alice"].get("/paper")
    assert 'href="/paper?source=live" aria-current="page"' in page.text


def test_paper_reads_the_stored_issue_after_its_stories_expire(world):
    db, a = world["db"], world["alice_id"]
    db.add_all([_story(a, 1, importance=5, title="Frozen headline"), _story(a, 2, title="Second story")])
    db.commit()
    publish_daily_briefing(db, user_id=a)
    db.query(Story).filter(Story.title == "Frozen headline").delete()
    db.add(_story(a, 9, importance=5, title="Came in later"))
    db.commit()
    page = world["alice"].get("/paper?source=paper")
    assert page.status_code == 200
    assert "Frozen headline" in page.text and "Second story" in page.text
    assert "Came in later" not in page.text
    assert "not on the reader yet" in page.text
    # The gone story has no buttons; the one still there does.
    remaining = db.query(Story).filter(Story.title == "Second story").one()
    assert f"/stories/{remaining.id}/favourite" in page.text


def test_paper_says_when_it_reached_the_reader(world):
    db, a = world["db"], world["alice_id"]
    db.add(_story(a, 1, importance=5))
    db.commit()
    publish_daily_briefing(db, user_id=a)
    today = datetime.now().date()
    sent = datetime.now(timezone.utc).replace(microsecond=0)
    db.add(
        SyncTask(
            user_id=a, task_id="t1", kind="crosspoint", status="complete",
            file_path=str(dated_briefing_path(today, user_id=a)), save_path=f"/news-{today.isoformat()}.epub",
            completed_at=sent,
        )
    )
    db.commit()
    page = world["alice"].get("/paper?source=paper")
    assert "Sent to the reader " + sent.astimezone().strftime("%H:%M") in page.text


def test_paper_from_before_front_pages_and_missing_days(world, tmp_path: Path):
    a = world["alice_id"]
    old = datetime.now().date() - timedelta(days=3)
    root = tmp_path / str(a)
    root.mkdir(parents=True, exist_ok=True)
    (root / f"news-{old.isoformat()}.epub").write_bytes(b"epub")
    page = world["alice"].get(f"/paper?source=paper&day={old.isoformat()}")
    assert "published before front pages were saved" in page.text
    assert f"/briefing?day={old.isoformat()}" in page.text
    missing = world["alice"].get("/paper?source=paper&day=2020-01-01")
    assert "No paper for this day" in missing.text


def test_paper_falls_back_to_yesterday_with_a_note(world, tmp_path: Path):
    a = world["alice_id"]
    yesterday = datetime.now().date() - timedelta(days=1)
    root = tmp_path / str(a)
    root.mkdir(parents=True, exist_ok=True)
    (root / f"news-{yesterday.isoformat()}.epub").write_bytes(b"epub")
    (root / f"news-{yesterday.isoformat()}.json").write_text(
        json.dumps({"paper_title": "Yesterday's paper", "published_at": "", "stories": [
            {"id": "999", "title": "From yesterday", "summary": "Text.", "source": "BBC", "category": "news", "importance": 4},
        ]}),
        encoding="utf-8",
    )
    page = world["alice"].get("/paper?source=paper")
    assert "From yesterday" in page.text
    assert "this is yesterday’s issue" in page.text
    assert front_page.long_date(yesterday) in page.text


# ── Start on, /briefing ──────────────────────────────────────────────────────────────


def test_start_on_front_page_redirects_bare_home_only(world):
    client = world["alice"]
    assert client.get("/").status_code == 200  # default: the Briefing
    user_settings_service.set_value(world["db"], world["alice_id"], "front_start", "paper")
    home = client.get("/")
    assert home.status_code == 303 and home.headers["location"] == "/paper"
    assert client.get("/briefing").status_code == 200
    assert client.get("/?day=yesterday").status_code == 200  # old day links keep working
    # Nav's Briefing link never bounces.
    assert 'href="/briefing"' in client.get("/briefing").text


def test_briefing_links_to_the_front_page_for_its_day(world):
    page = world["alice"].get("/briefing?day=yesterday")
    assert "/paper?source=briefing&amp;day=yesterday" in page.text
    assert 'class="icon-btn topbar-paper' in page.text


def test_story_actions_return_to_the_front_page(world):
    db, a = world["db"], world["alice_id"]
    story = _story(a, 1)
    db.add(story)
    db.commit()
    res = world["alice"].post(f"/stories/{story.id}/favourite", data={"next": "/paper?source=live&day=yesterday"})
    assert res.status_code == 303 and res.headers["location"] == "/paper?source=live&day=yesterday"
    res = world["alice"].post(f"/stories/{story.id}/favourite", data={"next": "https://evil.example/"})
    assert res.headers["location"] == "/briefing"


# ── Side boxes ───────────────────────────────────────────────────────────────────────


def test_box_settings_defaults_and_order(world):
    db, a = world["db"], world["alice_id"]
    boxes = front_boxes.box_settings(db, a)
    assert [b["key"] for b in boxes if b["on"]] == ["weather", "events"]
    front_boxes.save_box_settings(db, a, ["prices", "weather"], {"prices"})
    boxes = front_boxes.box_settings(db, a)
    assert [b["key"] for b in boxes][:2] == ["prices", "weather"]
    assert [b["key"] for b in boxes if b["on"]] == ["prices"]


def test_boxes_show_only_for_granted_apps_with_something_to_show(world, monkeypatch):
    today = date.today()
    answers = {
        ("notify", "get_weather"): {
            "configured": True, "place": "Copenhagen", "units": {"temperature": "°C"},
            "now": {"temp": 7, "conditions": "light rain"}, "today": {"high": 9, "low": 4, "rain_chance_pct": 60},
            "next_days": [{"day": "Sunday", "high": 8, "low": 3, "conditions": "cloudy"}],
        },
        ("eventtrakr", "get_events"): {"events": [
            {"title": "Jazz night", "start": f"{today.isoformat()}T20:00+01:00", "location": "Vega"},
            {"title": "Next week", "start": f"{(today + timedelta(days=5)).isoformat()}T20:00+01:00"},
        ]},
        ("pricewatch", "get_price_alerts"): {"watches": [{"status": "watching", "product": "Kettle"}]},
    }
    monkeypatch.setattr(front_boxes, "call_app", lambda app_id, tool, user, params=None: answers.get((app_id, tool)))
    db, a = world["db"], world["alice_id"]
    front_boxes.save_box_settings(db, a, ["weather", "events", "prices", "sport"], {"weather", "events", "prices", "sport"})
    page = world["alice"].get("/paper?source=live")
    assert "Jazz night" in page.text and "Next week" not in page.text
    assert "7° light rain, Copenhagen" in page.text  # the dateline ear
    assert "Price alerts" not in page.text  # no deal: nothing to show
    assert "fp-box-sport" not in page.text  # SportGuide isn't one of Alice's apps
    # Bob doesn't have EventTrakr: no What's on box, whatever his settings say.
    front_boxes.save_box_settings(db, world["bob_id"], ["events"], {"events"})
    assert "Jazz night" not in world["bob"].get("/paper?source=live").text
    # On a published paper the boxes say they're current, not part of the issue.
    assert "What&#39;s on today" in world["alice"].get("/paper?source=paper").text


def test_a_slow_or_failing_app_leaves_its_box_out(world):
    import time as _time
    from types import SimpleNamespace

    def caller(app_id, tool, user, params=None):
        if app_id == "notify":
            _time.sleep(front_boxes.BUDGET_S + 0.6)
            return {"configured": True, "now": {"temp": 1}}
        raise RuntimeError("down")

    db, a = world["db"], world["alice_id"]
    user = SimpleNamespace(user_id=ALICE, can_access=lambda app_id: True)
    started = _time.monotonic()
    assert front_boxes.load_boxes(db, a, user, caller=caller) == []
    assert _time.monotonic() - started < front_boxes.BUDGET_S + 0.5
    assert front_boxes.load_boxes(db, a, None, caller=caller) == []  # no StonePi sign-in


# ── Settings → General → Front page ──────────────────────────────────────────────────


def test_settings_save_front_page(world):
    client = world["alice"]
    page = client.get("/settings?tab=device&panel=frontpage")
    assert page.status_code == 200 and 'data-settings-panel-card="frontpage"' in page.text
    res = client.post(
        "/settings",
        data={
            "tab": "device", "front_page_form": "1", "front_start": "paper",
            "front_boxes_order": "sport,weather,events,reminders,prices", "front_box": ["sport", "weather"],
        },
    )
    assert res.status_code in (200, 303)
    db, a = world["db"], world["alice_id"]
    assert front_page.start_on(db, a) == "paper"
    boxes = front_boxes.box_settings(db, a)
    assert [b["key"] for b in boxes][:2] == ["sport", "weather"]
    assert {b["key"] for b in boxes if b["on"]} == {"sport", "weather"}


def test_print_sheet_and_css_allow_more_than_one_page(world):
    # Screen shell uses overflow:hidden + 100dvh; print must clear both or only page 1 prints.
    page = world["alice"].get("/paper?source=live")
    assert page.status_code == 200
    assert 'data-fp-print="A4"' in page.text and 'data-fp-print="A3"' in page.text
    assert 'src="/static/js/paper.js' in page.text
    css = (Path(__file__).resolve().parents[1] / "app" / "static" / "css" / "paper.css").read_text(encoding="utf-8")
    print_block = css.split("@media print", 1)[1]
    assert "height: auto !important" in print_block
    assert "overflow: visible !important" in print_block
    assert "max-height: none !important" in print_block


def test_lead_photo_floats_right_so_copy_wraps(world):
    db, a = world["db"], world["alice_id"]
    db.add(
        _story(
            a, 1, importance=5, title="Lead with photo",
            summary="Standfirst sentence. Body keeps going after that.",
            image_url="https://example.com/lead.jpg",
        )
    )
    db.commit()
    page = world["alice"].get("/paper?source=live")
    assert page.status_code == 200
    html = page.text
    photo_at = html.find('class="fp-photo"')
    stand_at = html.find('class="fp-standfirst"')
    assert photo_at != -1 and stand_at != -1 and photo_at < stand_at
    css = (Path(__file__).resolve().parents[1] / "app" / "static" / "css" / "paper.css").read_text(encoding="utf-8")
    assert "float: right" in css
    assert 'grid-template-areas: "head head" "photo stand"' not in css
    # Body clears under the photo, then two columns across the full width (incl. under the photo).
    lead = css.split(".fp-lead.has-photo > .fp-lead-body", 1)[1].split("}", 1)[0]
    assert "clear: both" in lead and "column-count: 2" in lead
