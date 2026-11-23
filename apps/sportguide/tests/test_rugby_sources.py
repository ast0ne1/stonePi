"""B15 international rugby (World Rugby + AusSportGuide) and B16 times in the person's timezone."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db, routes
from app.collectors import ausportguide, worldrugby
from app.timeutil import format_updated, normalize_rugby_league
from stonepi_auth.session import COOKIE_NAME, CSRF_COOKIE, encode_session

CPH = ZoneInfo("Europe/Copenhagen")
# Saturday 21 November 2026, 09:30 in Copenhagen (19:30 in Melbourne).
NOW = datetime(2026, 11, 21, 9, 30, tzinfo=CPH)
ADAM = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
SECRET = "sg-rugby-secret"


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "sport.sqlite")
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "_system_timezone", lambda: "")
    db.init_db()


def _cph(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(CPH).strftime("%a %H:%M")


# -- AusSportGuide page (shape of the live page on 2026-11-21) -------------------

AUS_BODY = """Live TV guide
All sports
Today
Tomorrow
22 Nov
Featured events
Today
6:30PM
Australia - England
Cricket | Twenty20 International
Fox Cricket
Tomorrow
4:00AM
Mateusz Legierski - Ivan Buchinger
MMA | Oktagon
DAZN
Rem.
6:30AM
Wales - Australia
Rugby Union | Nations Championship
Stan Sport
Rem.
More
 Cricket
Events · 1
International
19:15
Australia - England
Twenty20 International
Fox Cricket
 Rugby Union
Events · 3
⌄
Premiership Rugby Cup United Kingdom
23:00
 Rem.
Saracens - Harlequins F.C.
Premiership Rugby Cup
Youtube
World Rugby Nations Cup
03:30
Romania - Canada
World Rugby Nations Cup
Youtube
20:00
 Rem.
Hong Kong - Tonga
World Rugby Nations Cup
Live in 1 min
Stan Sport
 Motorsport
Events · 1
11:15
F1: Las Vegas Practice 3
"""


def _aus_rows():
    return {r.title: r for r in ausportguide.parse_page(AUS_BODY, [], now=NOW)}


def test_24_hour_morning_times_are_not_read_as_pm():
    rows = _aus_rows()
    # 03:30 Melbourne on Sat 21 Nov is Fri 17:30 in Copenhagen (was stored 12 h late).
    assert _cph(rows["Romania - Canada"].starts_at) == "Fri 17:30"
    assert _cph(rows["Saracens - Harlequins F.C."].starts_at) == "Sat 13:00"
    assert _cph(rows["Hong Kong - Tonga"].starts_at) == "Sat 10:00"


def test_featured_tomorrow_test_is_listed_with_its_channel():
    wales = _aus_rows()["Wales - Australia"]
    assert wales.sport == "rugby"
    assert wales.league == "Internationals"
    assert _cph(wales.starts_at) == "Sat 20:30"  # 06:30 Sunday in Melbourne
    assert "Stan Sport" in wales.channels


def test_featured_twin_of_a_section_fixture_is_not_listed_twice():
    cricket = [r for r in ausportguide.parse_page(AUS_BODY, [], now=NOW) if r.sport == "cricket"]
    assert len(cricket) == 1
    assert _cph(cricket[0].starts_at) == "Sat 09:15"


def test_rugby_league_comes_from_the_competition_line():
    rows = _aus_rows()
    assert rows["Romania - Canada"].league == "Internationals"
    assert rows["Hong Kong - Tonga"].league == "Internationals"
    assert rows["Saracens - Harlequins F.C."].league == "Other"
    assert not any(r.sport == "mma" for r in rows.values())


def test_more_rugby_nations_and_sevens():
    assert normalize_rugby_league("USA vs Australia A") == "Internationals"
    assert normalize_rugby_league("Spain - Samoa Rugby Union") == "Internationals"
    assert normalize_rugby_league("Fiji 7s v France 7s") == "Sevens"
    assert normalize_rugby_league("Bristol vs Leicester Tigers") == "Other"


# -- World Rugby feed -------------------------------------------------------------


def _match(mid, home, away, iso, event, sport="MRU"):
    millis = int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)
    return {
        "matchId": mid,
        "sport": sport,
        "time": {"millis": millis, "gmtOffset": 0.0, "label": iso[:10]},
        "teams": [{"name": home}, {"name": away}],
        "events": [{"label": event}],
        "status": "U",
    }


WR_PAYLOAD = {
    "pageInfo": {"page": 0, "numPages": 1},
    "content": [
        _match("m1", "England", "New Zealand", "2026-11-21T14:10:00Z", "Nations Championship 2026"),
        _match("m2", "Wales", "Australia", "2026-11-21T20:10:00Z", "Nations Championship 2026"),
        _match("m3", "Hong Kong China", "Tonga", "2026-11-21T09:00:00Z", "World Rugby Nations Cup 2026"),
        _match("m4", "Hong Kong China", "Tonga", "2026-11-21T06:00:00Z", "Women's Internationals 2026", "WRU"),
        _match("m5", "Fiji 7s", "France 7s", "2026-11-28T08:00:00Z", "Men's Sevens Series 2027", "MRS"),
        _match("m6", "Saracens", "Harlequins", "2026-11-21T12:00:00Z", "Premiership Rugby Cup 2027"),
        _match("m7", "Union Bordeaux-Begles", "Montpellier", "2026-11-28T15:00:00Z", "Top 14 2027"),
    ],
}


def test_world_rugby_keeps_internationals_only():
    rows = {r.title: r for r in worldrugby.parse_matches(WR_PAYLOAD)}
    assert set(rows) == {
        "England v New Zealand | Nations Championship",
        "Wales v Australia | Nations Championship",
        "Hong Kong China v Tonga | World Rugby Nations Cup",
        "Hong Kong China W v Tonga W | Women's Internationals",
        "Fiji 7s v France 7s | Men's Sevens Series",
    }
    eng = rows["England v New Zealand | Nations Championship"]
    assert (eng.sport, eng.league, eng.starts_at) == ("rugby", "Internationals", "2026-11-21T14:10:00Z")
    assert rows["Fiji 7s v France 7s | Men's Sevens Series"].league == "Sevens"


def test_world_rugby_fetch_reads_every_page(monkeypatch):
    pages = [
        {"pageInfo": {"numPages": 2}, "content": WR_PAYLOAD["content"][:2]},
        {"pageInfo": {"numPages": 2}, "content": WR_PAYLOAD["content"][2:]},
    ]
    asked = []

    def fake_get(client, start, end, page):
        asked.append((start, end, page))
        return pages[page]

    monkeypatch.setattr(worldrugby, "_get", fake_get)
    rows = worldrugby.fetch_listings(now=NOW.astimezone(timezone.utc))
    assert [a[2] for a in asked] == [0, 1]
    assert asked[0][:2] == ("2026-11-20", "2026-11-29")
    assert len(rows) == 5


def test_same_match_from_both_sources_is_one_card_with_the_channel():
    db.replace_source_listings("ausportguide", [r.as_dict() for r in ausportguide.parse_page(AUS_BODY, [], now=NOW)])
    db.replace_source_listings("worldrugby", [r.as_dict() for r in worldrugby.parse_matches(WR_PAYLOAD)])
    rugby = db.query_listings(sport="rugby", starts_from="2026-11-20T00:00:00Z", starts_to="2026-11-22T00:00:00Z")
    titles = [r["title"] for r in rugby]
    assert "Wales - Australia" not in titles
    wales = next(r for r in rugby if r["title"].startswith("Wales v Australia"))
    assert "Stan Sport" in wales["channels"]
    # Men's Hong Kong v Tonga merges; the women's match three hours earlier stays its own card.
    assert "Hong Kong - Tonga" not in titles
    assert "Hong Kong China W v Tonga W | Women's Internationals" in titles
    # Club rugby only on AusSportGuide stays.
    assert "Saracens - Harlequins F.C." in titles
    assert db.count_on_now("2026-11-20T00:00:00Z", "2026-11-22T00:00:00Z") == len(
        db.query_listings(starts_from="2026-11-20T00:00:00Z", starts_to="2026-11-22T00:00:00Z")
    )


# -- B16: times in the person's timezone ------------------------------------------


def test_format_updated_uses_the_persons_zone():
    assert format_updated("2026-11-21T06:02:11Z", "Europe/Copenhagen") == "Sat 21 Nov, 07:02"
    assert format_updated("2026-11-21T06:02:11Z", "Australia/Melbourne") == "Sat 21 Nov, 17:02"
    assert format_updated("", "Europe/Copenhagen") == ""


def test_household_timezone_falls_back_to_what_people_picked():
    assert db.household_timezone() == db.DEFAULT_TIMEZONE
    db.set_pref(ADAM, "timezone", "Europe/Copenhagen")
    assert db.household_timezone() == "Europe/Copenhagen"
    db.set_pref(db.LOCAL_KEY, "timezone", "Europe/London")
    assert db.household_timezone() == "Europe/London"


def test_household_timezone_uses_the_pis_zone_before_melbourne(monkeypatch):
    monkeypatch.setattr(db, "_system_timezone", lambda: "Europe/Copenhagen")
    assert db.household_timezone() == "Europe/Copenhagen"


def test_sources_page_shows_updated_times_in_the_persons_zone(monkeypatch):
    monkeypatch.setattr(routes, "_session_secret", lambda: SECRET)
    monkeypatch.setattr(routes, "bell_context", lambda user, **kw: {"show": False})
    from app.services import favicon

    monkeypatch.setattr(favicon, "map_for_sources", lambda ids: {})
    db.set_pref(ADAM, "timezone", "Europe/Copenhagen")
    db.set_meta("last_refresh_at", "2026-11-21T05:00:04Z")
    with db.db() as conn:
        conn.execute("UPDATE sources SET last_ok_at = '2026-11-21T05:00:01Z' WHERE id = 'worldrugby'")
    app = FastAPI()
    app.include_router(routes.router)
    c = TestClient(app)
    c.cookies.set(CSRF_COOKIE, "csrf")
    c.cookies.set(
        COOKIE_NAME,
        encode_session(secret=SECRET, user_id=ADAM, username="alex", display_name="Alex", is_admin=True,
                       apps=["sportguide"], session_id="s", phone_alerts=True),
    )
    html = c.get("/sources").text
    assert "Last refreshed: Sat 21 Nov, 06:00." in html
    assert "Updated Sat 21 Nov, 06:00" in html
    assert "T05:00:01Z" not in html
    assert "World Rugby" in html


# -- B17: page furniture is not a fixture -----------------------------------------

FOOTER_NEAR = (
    "More articles 07:59pm | AEDT - Sydney Change Try our free mobile app Sports TV listings, alerts and more. "
    "Get the app Latest news AFLW Finals 2026: Preliminary Finals, Grand Final and Live TV Guide 15.11. "
    "Sport on TV Australia This Weekend: AFLW, F1, Tennis & Football 15.11. All news 10 BOLD ABC Australia Fox Cricket"
)


def test_clock_and_app_blurb_in_the_footer_are_not_a_fixture():
    icons = [
        {"src": "/images/channel-live-guide/10-bold.png", "alt": "10 BOLD", "near": FOOTER_NEAR},
        {"src": "/images/channel-live-guide/fox-cricket.png", "alt": "Fox Cricket", "near": FOOTER_NEAR},
    ]
    body = AUS_BODY + "\nMore articles\n07:59pm | AEDT - Sydney\nChange\nTry our free mobile app\nLatest news\n"
    rows = ausportguide.parse_page(body, icons, now=NOW)
    assert not [r.title for r in rows if "AEDT" in r.title or "mobile app" in r.title]
    assert not [r for r in rows if r.sport == "afl"]
    assert {r.title for r in rows} == set(_aus_rows())


def test_plausible_titles():
    ok = ausportguide.plausible_title
    assert ok("Wales - Australia")
    assert ok("Saracens Vs. Harlequins | Premiership Rugby Cup - Youtube")
    assert ok("Odi: South Africa V Australia G3 | Cricket")
    assert ok("AFL Grand Final")
    assert not ok("AEDT - Sydney Change Try our free mobile app Sports TV listings")
    assert not ok("AEDT - Sydney")
    assert not ok("Penrith Panthers - " + "x" * 80)


def test_browser_check_page_keeps_the_stored_listings(monkeypatch):
    import contextlib
    import types

    import stonepi_browser

    from app.services import ingest

    db.replace_source_listings("ausportguide", [r.as_dict() for r in ausportguide.parse_page(AUS_BODY, [], now=NOW)])
    before = len(db.query_listings(limit=500))

    class Page:
        def goto(self, *a, **k): pass
        def wait_for_timeout(self, *a): pass
        def get_by_role(self, *a, **k): return types.SimpleNamespace(count=lambda: 0)
        def evaluate(self, *a):
            return {"body": "Checking your browser before accessing\nausportguide.com\n\nPlease wait for up to 5 seconds...", "icons": []}

    class Browser:
        def new_page(self, **k): return Page()
        def close(self): pass

    class PW:
        chromium = types.SimpleNamespace(launch=lambda **k: Browser())
        def __enter__(self): return self
        def __exit__(self, *a): pass

    monkeypatch.setattr(stonepi_browser, "chromium_lock", contextlib.nullcontext)
    monkeypatch.setattr(ausportguide, "_browser", lambda: PW())
    result = ingest.refresh_one("ausportguide")
    assert result["ok"] is False and "browser check" in result["error"]
    assert len(db.query_listings(limit=500)) == before
