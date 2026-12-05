"""Season's Greetings (F30): which scene shows when, and the takeover on the panel."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from stonepi_display import carthing

from app import routes, seasons
from test_panel import TOKEN, _panel, env  # noqa: F401 (fixture)

CPH = {"lat": 55.68, "lon": 12.57}
OFFSET = 3_600_000  # Copenhagen in winter


def _at(text: str, opts: dict | None = None, where: dict | None = None, pages: bool = False) -> dict:
    """The season at a Copenhagen local time, e.g. "2026-12-05T19:30"."""
    local = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
    utc_ms = int(local.timestamp() * 1000) - OFFSET
    return seasons.season({**carthing.SAVER_DEFAULTS["seasons"], **(opts or {})}, where, utc_ms, OFFSET, pages)


def test_quiet_outside_the_holidays():
    for day in ("2026-11-20T12:00", "2026-12-27T12:00", "2026-12-31T20:00", "2027-06-01T12:00"):
        ss = _at(day)
        assert ss["active"] is False and ss["view"] is None
    assert _at("2026-12-28T12:00")["back_on"] == "1 December"
    # 2032: Hanukkah starts before December.
    assert _at("2032-11-01T12:00")["back_on"] == "27 November"


def test_tree_fills_up_through_december():
    first = _at("2027-12-01T12:00")["christmas"]
    eve = _at("2027-12-24T12:00")["christmas"]
    assert first["title"] == "24 days until Christmas" and eve["title"] == "Christmas Eve"
    assert len(first["tree"]["presents"]) == 0 and len(eve["tree"]["presents"]) == 16
    assert sum(len(g) for g in first["tree"]["light_groups"]) == 16
    assert first["tree"]["star_lit"] is False and eve["tree"]["star_lit"] is True
    day = _at("2027-12-25T12:00")
    assert day["christmas"]["festive"] and day["christmas"]["title"] == "Merry Christmas"
    assert day["thoughts"][0] == seasons.CHRISTMAS[24]


def test_hanukkah_candles_follow_sunset():
    # 2026: the first candle on the evening of 4 December. Copenhagen sunset is about 15:37.
    before = _at("2026-12-04T15:00", {"overlap": "hanukkah"}, CPH)["hanukkah"]
    after = _at("2026-12-04T16:00", {"overlap": "hanukkah"}, CPH)["hanukkah"]
    assert before["night"] == 0 and before["title"] == "Hanukkah begins tonight"
    assert after["night"] == 1 and after["sub"] == "First night"
    # Without a place, the evening hour stands in.
    assert _at("2026-12-04T16:00", {"overlap": "hanukkah", "evening_hour": 17})["hanukkah"]["night"] == 0
    assert _at("2026-12-11T20:00", {"overlap": "hanukkah"}, CPH)["hanukkah"]["night"] == 8
    # The eighth day ends at nightfall.
    assert _at("2026-12-12T12:00", {"overlap": "hanukkah"}, CPH)["hanukkah"]["night"] == 8
    assert _at("2026-12-12T18:00", {}, CPH)["hanukkah"] is None
    lit = [h for h in _at("2026-12-06T20:00", {"overlap": "hanukkah"}, CPH)["hanukkah"]["menorah"]["holders"] if h["lit"]]
    assert len(lit) == 3 and lit[-1]["x"] == seasons.HOLDERS[-1]  # night one's candle on the far right


def test_both_holidays_follow_the_overlap_setting():
    noon, night = "2026-12-05T12:00", "2026-12-05T19:00"
    assert _at(noon, {}, CPH)["view"] == "christmas" and _at(night, {}, CPH)["view"] == "hanukkah"
    assert _at(night, {"overlap": "christmas"}, CPH)["view"] == "christmas"
    split = _at(noon, {"overlap": "split"}, CPH)
    assert split["view"] == "split" and split["thoughts"][:2] == [seasons.CHRISTMAS[4], seasons.HANUKKAH[1]]
    a = _at("2026-12-05T12:00", {"overlap": "rotate", "rotate_min": 5})
    b = _at("2026-12-05T12:05", {"overlap": "rotate", "rotate_min": 5})
    assert {a["view"], b["view"]} == {"christmas", "hanukkah"}
    assert _at(noon, {}, CPH)["note"] == "Hanukkah · first night"


def test_widget_pages_stand_in_for_a_holiday_that_is_not_on():
    assert "pages" not in _at("2026-12-05T12:00", {}, CPH)
    both = _at("2026-12-05T12:00", {}, CPH, pages=True)
    assert [p["view"] for p in both["pages"]] == list(seasons.PAGE_VIEWS)
    assert both["pages"][1]["hanukkah"]["night"] == 1 and both["pages"][1]["thoughts"][0] == seasons.HANUKKAH[1]
    # 1 December 2026: Christmas only; the hanukkiah waits, unlit.
    early = _at("2026-12-01T12:00", {}, CPH, pages=True)["pages"]
    assert early[1]["hanukkah"]["title"] == "Hanukkah begins in 3 days"
    assert early[1]["hanukkah"]["sub"] == "The first candle on 4 December"
    assert not any(h["lit"] for h in early[1]["hanukkah"]["menorah"]["holders"])
    assert early[1]["thoughts"][0] not in seasons.HANUKKAH and early[1]["note"] == "24 days until Christmas"
    assert _at("2026-12-20T12:00", {}, CPH, pages=True)["pages"][1]["hanukkah"]["title"] == "Hanukkah"
    # 2027: Hanukkah runs into January; after the 26th the tree stays dressed.
    late = _at("2027-12-29T20:00", {}, CPH, pages=True)
    assert late["view"] == "hanukkah"
    tree = late["pages"][0]["christmas"]
    assert tree["title"] == "Season’s greetings" and tree["tree"]["star_lit"] and not tree["festive"]
    assert _at("2028-01-01T12:00", {}, CPH, pages=True)["pages"][0]["christmas"]["title"] == "Season’s greetings"
    assert _at("2027-08-01T12:00", {}, None, pages=True)["active"] is False


def test_next_change_is_the_nearest_of_midnight_sunset_and_turn():
    ss = _at("2026-12-05T12:00", {}, CPH)
    sunset = datetime.fromtimestamp(ss["next_ms"] / 1000 + OFFSET / 1000, tz=timezone.utc)
    assert (sunset.hour, sunset.day) == (15, 5)
    late = _at("2026-12-05T23:00", {}, CPH)
    assert datetime.fromtimestamp((late["next_ms"] + OFFSET) / 1000, tz=timezone.utc).hour == 0
    turn = _at("2026-12-05T12:02", {"overlap": "rotate", "rotate_min": 5}, CPH)
    assert datetime.fromtimestamp((turn["next_ms"] + OFFSET) / 1000, tz=timezone.utc).minute == 5


def test_sun_times_for_copenhagen():
    rise, sunset = seasons.sun_times(2026, 12, 21, 55.68, 12.57)
    rise_t = datetime.fromtimestamp(rise / 1000, tz=timezone.utc)
    set_t = datetime.fromtimestamp(sunset / 1000, tz=timezone.utc)
    assert (rise_t.hour, set_t.hour) == (7, 14)  # 08:37 and 15:38 local
    assert seasons.sun_times(2026, 12, 21, 80.0, 0.0) is None  # polar night


def test_options_are_normalised():
    ss = carthing.normalize_config({})["idle"]["saver"]["seasons"]
    assert ss == carthing.SAVER_DEFAULTS["seasons"] and ss["on"] is False
    raw = {"on": 1, "overlap": "both", "rotate_min": 999, "evening_hour": "18", "motion": False}
    got = carthing.normalize_config({"idle": {"saver": {"seasons": raw}}})["idle"]["saver"]["seasons"]
    assert got["on"] is True and got["overlap"] == "auto" and got["rotate_min"] == 240
    assert got["evening_hour"] == 18 and got["motion"] is False
    cfg = carthing.normalize_config({"pages": [{"widgets": [{"id": "seasons", "size": "small"}]}]})
    assert cfg["pages"][0]["widgets"] == [{"id": "seasons", "size": "full"}]


def _cfg(on: bool) -> dict:
    return carthing.normalize_config({"idle": {"saver": {"style": "matrix", "seasons": {"on": on}}}})


def test_saver_takeover_only_while_on_and_in_season(env, monkeypatch):  # noqa: F811
    client, panel, _ = env
    client.cookies.set(routes.TOKEN_COOKIE, TOKEN)
    monkeypatch.setenv(seasons.AT_ENV, "2026-12-05T12:00")
    panel["value"] = _panel(config=_cfg(False))
    off = client.get("/v/saver").text
    assert 'data-saver="matrix"' in off and "data-season-next" not in off
    panel["value"] = _panel(config=_cfg(True))
    on = client.get("/v/saver").text
    assert "saver-seasons" in on and "ss-view-christmas" in on and "data-season-next" in on
    assert 'data-saver="matrix"' not in on and seasons.CHRISTMAS[4] in on and 'class="sv-t ' in on
    # Out of season: the chosen style, still watching for the season to start.
    monkeypatch.setenv(seasons.AT_ENV, "2026-12-28T12:00")
    quiet = client.get("/v/saver").text
    assert 'data-saver="matrix"' in quiet and "data-season-next" in quiet and "saver-seasons" not in quiet


def test_seasons_widget_full_page(env, monkeypatch):  # noqa: F811
    client, panel, _ = env
    client.cookies.set(routes.TOKEN_COOKIE, TOKEN)
    monkeypatch.setenv(seasons.AT_ENV, "2026-12-25T12:00")
    cfg = carthing.normalize_config({"pages": [{"name": "Xmas", "widgets": [{"id": "seasons", "size": "full"}]}]})
    panel["value"] = _panel(config=cfg)
    home = client.get("/v/home").text
    assert "lay-seasons" in home and "ss-widget" in home and 'data-ss-rotate="0"' in home
    assert "ss-snow" in home and "Merry Christmas" in home
    # Three pages, opening on the screensaver's scene: the tree on Christmas Day.
    assert re.findall(r'data-ss-page="(\w+)"( hidden)?', home) == [("christmas", ""), ("hanukkah", " hidden"), ("split", " hidden")]
    assert home.count("<i></i>") >= 2 and '<i class="on"></i>' in home
    # The saver sits over the page: a shared gradient id would paint the tree from a hidden copy.
    cfg["idle"]["saver"]["seasons"].update(on=True, overlap="split", widget_rotate_min=2)
    panel["value"] = _panel(config=cfg)
    monkeypatch.setenv(seasons.AT_ENV, "2026-12-05T12:00")
    home = client.get("/v/home").text
    home_ids = re.findall(r'\bid="([^"]+)"', home)
    saver_ids = re.findall(r'\bid="([^"]+)"', client.get("/v/saver").text)
    assert "ss-widget1-needles" in home_ids and "ss-widget3-needles" in home_ids and "ss-saver-gold" in saver_ids
    assert len(home_ids) == len(set(home_ids)) and not set(home_ids) & set(saver_ids)
    assert 'data-ss-rotate="120000"' in home and 'data-ss-page="split">' in home
    monkeypatch.setenv(seasons.AT_ENV, "2026-08-01T12:00")
    assert "Back on 1 December" in client.get("/v/home").text
