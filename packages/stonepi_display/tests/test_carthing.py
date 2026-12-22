from __future__ import annotations

from pathlib import Path

import pytest

from stonepi_display import carthing


@pytest.fixture()
def store(tmp_path: Path):
    carthing.configure_carthing(tmp_path)
    return tmp_path


def test_default_config_is_already_normal():
    cfg = carthing.default_config()
    assert carthing.normalize_config(cfg) == cfg


def test_normalize_drops_unknown_and_disallowed():
    cfg = carthing.normalize_config(
        {
            "id": "Kitchen Panel!",
            "home": {"widgets": ["newscast", "pricewatch", "newscast", "system"]},
            "allowed_actions": ["open:newscast", "select", "bogus"],
            "controls": {"preset1": "open:newscast", "preset2": "open:sportguide", "dial_press": "select", "nope": "home"},
            "clock": {"face": "nixie", "color": "#abcdef", "accent": "red", "seconds": True},
            "idle": {"screensaver_after_s": 1, "quiet_hours": {"from": "25:00", "mode": "off"}},
        }
    )
    assert cfg["id"] == "kitchen-panel"
    # A single Home (schema 1) becomes page 1, small cards
    assert cfg["pages"] == [{"name": "Home", "widgets": [{"id": "newscast", "size": "small"}, {"id": "system", "size": "small"}]}]
    # home + back are always allowed; page actions, Sleep, Open Weather, Music and Radio didn't exist yet, so they're allowed too
    assert set(cfg["allowed_actions"]) == {
        "home", "back", "select", "open:newscast", "sleep", "open:weather", "open:music", "open:radio",
        "open:audio", "open:pocket_tank",
        *carthing.PAGE_ACTION_IDS, *carthing.MUSIC_ACTION_IDS, *carthing.RADIO_ACTION_IDS,
    }
    assert cfg["controls"]["preset1"] == "open:newscast"
    assert cfg["controls"]["preset2"] is None  # not allowed → unmapped
    assert "nope" not in cfg["controls"]
    assert cfg["clock"]["face"] == "digital_bold"
    assert cfg["clock"]["color"] == "#ABCDEF"
    assert cfg["clock"]["accent"] == "#C7BBA8"  # Sand: design-system default (F6)
    assert cfg["clock"]["seconds"] is True
    assert cfg["idle"]["screensaver_after_s"] == 10
    assert cfg["idle"]["quiet_hours"]["from"] == "22:30"
    assert cfg["idle"]["quiet_hours"]["mode"] == "off"


def test_image_background_needs_asset_id():
    cfg = carthing.normalize_config({"idle": {"background": {"type": "image", "value": "../etc/passwd"}}})
    assert cfg["idle"]["background"] == {"type": "solid", "value": "#0B0D0E"}
    cfg = carthing.normalize_config({"idle": {"background": {"type": "image", "value": "0123456789abcdef"}}})
    assert cfg["idle"]["background"]["type"] == "image"


def test_weather_needs_both_coordinates():
    assert carthing.normalize_config({"weather": {"lat": 55.7}})["weather"]["lat"] is None
    w = carthing.normalize_config({"weather": {"lat": "55.6761", "lon": 12.5683, "label": "Copenhagen"}})["weather"]
    assert (w["lat"], w["lon"], w["label"]) == (55.6761, 12.5683, "Copenhagen")


def test_store_seeds_default_and_snapshots(store: Path):
    rows = carthing.list_configs()
    assert [r["id"] for r in rows] == ["default"] and rows[0]["active"]
    cfg = carthing.active_config()
    for face in ("segment", "words", "analogue"):
        cfg["clock"]["face"] = face
        carthing.save_config(cfg)
    snaps = carthing.list_snapshots("default")
    assert len(snaps) == 3
    restored = carthing.restore_snapshot("default", snaps[-1]["id"])
    assert restored["clock"]["face"] == "digital_bold"


def test_snapshots_are_capped(store: Path):
    cfg = carthing.active_config()
    for _ in range(carthing.MAX_SNAPSHOTS + 4):
        carthing.save_config(cfg)
    assert len(carthing.list_snapshots("default")) == carthing.MAX_SNAPSHOTS


def test_copy_activate_delete(store: Path):
    carthing.list_configs()
    clone = carthing.copy_config("default", "Night")
    assert clone["id"] == "night"
    assert carthing.copy_config("default", "Night")["id"] == "night-2"
    carthing.activate_config("night")
    assert carthing.active_config()["id"] == "night"
    with pytest.raises(ValueError):
        carthing.delete_config("night")
    carthing.delete_config("default")
    assert {r["id"] for r in carthing.list_configs()} == {"night", "night-2"}


def test_import_never_overwrites(store: Path):
    carthing.list_configs()
    exported = carthing.export_config("default")
    imported = carthing.import_config(exported)
    assert imported["id"] != "default"
    with pytest.raises(ValueError):
        carthing.import_config(["not", "a", "config"])


def test_token_pairing(store: Path):
    token = carthing.new_pairing_token()
    device = carthing.load_device()
    assert carthing.token_ok(token, device["token_hash"])
    assert not carthing.token_ok("wrong", device["token_hash"])
    newer = carthing.new_pairing_token()
    assert not carthing.token_ok(token, carthing.load_device()["token_hash"])
    assert carthing.token_ok(newer, carthing.load_device()["token_hash"])


def test_pin(store: Path):
    with pytest.raises(ValueError):
        carthing.set_pin(None, enabled=True)  # nothing set yet
    with pytest.raises(ValueError):
        carthing.set_pin("12a4", enabled=True)
    device = carthing.set_pin("4821", enabled=True)
    assert device["pin"]["enabled"]
    assert carthing.pin_ok("4821", device["pin"])
    assert not carthing.pin_ok("4822", device["pin"])
    off = carthing.set_pin(None, enabled=False)
    assert not off["pin"]["enabled"] and off["pin"]["hash"]  # PIN kept, just switched off


def test_public_state_rev_changes_with_config(store: Path):
    first = carthing.public_state()
    assert first["config"]["id"] == "default" and "salt" in first["pin"]
    cfg = carthing.active_config()
    cfg["clock"]["color"] = "#FF4D4D"
    carthing.save_config(cfg)
    assert carthing.public_state()["rev"] != first["rev"]


# ── Pages (schema 2) ─────────────────────────────────────────────────────────

SCHEMA_1 = {
    "id": "kitchen",
    "name": "Kitchen",
    "updated": "2026-10-02T10:00:00+00:00",
    "home": {"widgets": ["pinboard", "system"]},
    "allowed_actions": ["home", "back", "next", "prev", "select", "open:pinboard"],
    "controls": {"dial_cw": "next", "dial_ccw": "prev", "dial_press": "select", "back": "back"},
    "idle": {"screensaver_after_s": 120},
}


def test_schema_1_file_loads_as_page_one(store: Path):
    import json

    folder = store / "carthing" / "configs"
    folder.mkdir(parents=True)
    (folder / "kitchen.json").write_text(json.dumps(SCHEMA_1), encoding="utf-8")
    cfg = carthing.get_config("kitchen")
    assert cfg["schema"] == carthing.CONFIG_SCHEMA
    assert cfg["pages"] == [{"name": "Home", "widgets": [{"id": "pinboard", "size": "small"}, {"id": "system", "size": "small"}]}]
    assert cfg["rotation"] == {"every_s": 0, "resume_after_s": 30}
    assert "next_page" in cfg["allowed_actions"] and "page:2" in cfg["allowed_actions"]
    assert "open:newscast" not in cfg["allowed_actions"]  # the rest of the old allow-list is kept as it was
    assert cfg["controls"]["dial_cw"] == "next" and cfg["idle"]["screensaver_after_s"] == 120
    assert "home" not in cfg
    # Reading never rewrites the file; saving does, as schema 2.
    assert "home" in json.loads((folder / "kitchen.json").read_text(encoding="utf-8"))
    carthing.save_config(cfg)
    assert json.loads((folder / "kitchen.json").read_text(encoding="utf-8"))["schema"] == 2


def test_old_export_imports_and_new_export_is_marked(store: Path):
    carthing.list_configs()
    imported = carthing.import_config({"stonepi_carthing_config": 1, **SCHEMA_1})
    assert imported["id"] == "kitchen" and [w["id"] for w in imported["pages"][0]["widgets"]] == ["pinboard", "system"]
    exported = carthing.export_config("kitchen")
    assert exported["stonepi_carthing_config"] == 2 and exported["pages"] == imported["pages"]
    assert carthing.import_config(exported)["pages"] == imported["pages"]


def test_schema_2_allow_list_is_respected():
    cfg = carthing.normalize_config({"pages": [{"name": "A", "widgets": []}], "allowed_actions": ["select"]})
    # newer than this list
    assert set(cfg["allowed_actions"]) == {
        "home", "back", "select", "sleep", "open:weather", "open:music", "open:radio",
        "open:audio", "open:pocket_tank",
        *carthing.MUSIC_ACTION_IDS, *carthing.RADIO_ACTION_IDS,
    }
    cfg = carthing.normalize_config(
        {"pages": [], "allowed_actions": ["next_page", "page:2"], "controls": {"swipe_left": "next_page", "preset1": "page:2", "preset2": "page:9"}}
    )
    assert cfg["controls"]["swipe_left"] == "next_page" and cfg["controls"]["preset1"] == "page:2"
    assert cfg["controls"]["preset2"] is None
    assert cfg["pages"] == [{"name": "Home", "widgets": []}]  # never zero pages


def test_pages_keep_what_fits():
    cfg = carthing.normalize_config(
        {
            "pages": [
                {"name": "  Mixed  ", "widgets": [
                    {"id": "system", "size": "half"},
                    "newscast",
                    {"id": "clock", "size": "small"},
                    {"id": "pinboard", "size": "half"},  # 3 + 1 + 1 + 3 > 6: dropped
                    {"id": "eventtrakr", "size": "huge"},  # unknown size → small, fits (6)
                    {"id": "sportguide"},  # page full
                    {"id": "newscast", "size": "small"},  # repeat
                    {"id": "pricewatch", "size": "small"},  # not a widget
                ]},
                {"widgets": [{"id": "clock", "size": "full"}, {"id": "system", "size": "small"}]},
                "not a page",
            ]
            + [{"name": f"P{n}", "widgets": []} for n in range(10)],
            "rotation": {"every_s": 2, "resume_after_s": 99999},
        }
    )
    first, second = cfg["pages"][0], cfg["pages"][1]
    assert first["name"] == "Mixed"
    assert [(w["id"], w["size"]) for w in first["widgets"]] == [
        ("system", "half"), ("newscast", "small"), ("clock", "small"), ("eventtrakr", "small")
    ]
    assert second == {"name": "Page 2", "widgets": [{"id": "clock", "size": "full"}]}
    assert len(cfg["pages"]) == carthing.MAX_PAGES
    assert cfg["rotation"] == {"every_s": 5, "resume_after_s": 3600}
    assert carthing.normalize_config({"rotation": {"every_s": 0}})["rotation"]["every_s"] == 0


def test_screensaver_can_be_never():
    assert carthing.normalize_config({"idle": {"screensaver_after_s": 0}})["idle"]["screensaver_after_s"] == 0
    assert carthing.normalize_config({"idle": {"screensaver_after_s": 3}})["idle"]["screensaver_after_s"] == 10


def test_page_layout():
    small = lambda i: {"id": i, "size": "small"}  # noqa: E731
    half = lambda i: {"id": i, "size": "half"}  # noqa: E731
    assert carthing.page_layout([small("a"), small("b")]) == {"kind": "grid", "cols": [[small("a"), small("b")]]}
    assert carthing.page_layout([{"id": "c", "size": "full"}]) == {"kind": "full", "cols": [[{"id": "c", "size": "full"}]]}
    # A half sits on the side where it comes first; small ones stack in the other half.
    assert carthing.page_layout([half("s"), small("a"), small("b")])["cols"] == [[half("s")], [small("a"), small("b")]]
    assert carthing.page_layout([small("a"), half("s"), small("b")])["cols"] == [[small("a"), small("b")], [half("s")]]
    assert carthing.page_layout([half("x"), half("y")]) == {"kind": "split", "cols": [[half("x")], [half("y")]]}


def test_page_widget_ids_in_page_order():
    cfg = carthing.normalize_config(
        {"pages": [{"widgets": ["newscast", "clock"]}, {"widgets": ["system", {"id": "newscast", "size": "half"}]}]}
    )
    assert carthing.page_widget_ids(cfg) == ["newscast", "clock", "system"]


# -- Sleep (backlog U8) ---------------------------------------------------------


def test_sleep_is_a_screen_action_and_new_configs_map_it_to_swipe_up():
    assert {"id": "sleep", "label": "Sleep", "group": "Screen"} in carthing.ACTIONS
    cfg = carthing.default_config()
    assert cfg["controls"]["swipe_up"] == "sleep" and "sleep" in cfg["allowed_actions"]
    assert cfg["actions_known"] == list(carthing.ACTION_IDS)


def test_allow_list_saved_before_sleep_existed_allows_it_but_keeps_mappings():
    old = {"pages": [{"name": "A", "widgets": []}], "allowed_actions": ["select"], "controls": {"swipe_up": None}}
    cfg = carthing.normalize_config(old)
    assert "sleep" in cfg["allowed_actions"]
    assert cfg["controls"]["swipe_up"] is None  # existing setups keep their own mapping


def test_unticking_sleep_sticks_once_the_config_knows_about_it():
    saved = carthing.normalize_config(carthing.default_config())
    saved["allowed_actions"] = [a for a in saved["allowed_actions"] if a != "sleep"]
    again = carthing.normalize_config(saved)
    assert "sleep" not in again["allowed_actions"]
    assert again["controls"]["swipe_up"] is None  # a forbidden action is unmapped


def test_saved_colours_survive_new_defaults():
    """F6: Sand / Basalt are defaults for new configs only; saved choices are kept."""
    saved = {
        "clock": {"color": "#F5F1E8", "accent": "#FF7A1A"},
        "look": {"theme": "light", "accent": "#FF7A1A"},
        "idle": {"background": {"type": "gradient", "value": "midnight"}},
    }
    cfg = carthing.normalize_config(saved)
    assert (cfg["clock"]["color"], cfg["clock"]["accent"]) == ("#F5F1E8", "#FF7A1A")
    assert (cfg["look"]["theme"], cfg["look"]["accent"]) == ("light", "#FF7A1A")
    assert cfg["idle"]["background"] == {"type": "gradient", "value": "midnight"}
    fresh = carthing.normalize_config({})
    assert fresh["look"]["accent"] == "#C7BBA8" and fresh["idle"]["background"]["type"] == "solid"


def test_screensaver_style_defaults_and_old_configs():
    """U12: saved configs (no ``saver``) stay on the clock, with every style's defaults."""
    cfg = carthing.normalize_config({"idle": {"screensaver_after_s": 120}})
    assert cfg["idle"]["saver"] == {
        "style": "clock",
        "time_pos": "bottom-right",
        "time_size": "small",
        "time_backing": False,
        "logo": {"recolor": True, "corner": True, "speed": "slow", "time": False},
        "matrix": {"color": "#00FF41", "time": True, "speed": "normal", "density": "normal",
                   "time_pos": "center", "time_size": "xl"},
        "pipes": {"speed": "normal", "joints": "mixed", "time": False},
        "web": {"page_id": "", "refresh_min": 2, "time": False},
        "pixelworld": {"time": False, "title": False},
        "pocket_tank": {"time": False},
        "starfield": {"speed": "normal", "density": "normal", "color": False, "time": False},
        "mystify": {"speed": "normal", "shapes": 2, "trail": "normal", "time": False},
        "flowerbox": {"speed": "normal", "colors": "checker", "time": False},
        "maze": {"speed": "normal", "walls": "brick", "rat": True, "time": False},
        "seasons": {"on": False, "overlap": "auto", "rotate_min": 5, "evening_hour": 17,
                    "thought": True, "motion": True, "time": True, "widget_rotate_min": 0},
    }


def test_screensaver_style_options_are_kept_or_reset():
    raw = {
        "style": "matrix",
        "logo": {"recolor": False, "speed": "fast", "time": 1},
        "matrix": {"color": "#ff0000", "speed": "warp", "density": "dense", "time": False, "extra": 1},
    }
    saver = carthing.normalize_config({"idle": {"saver": raw}})["idle"]["saver"]
    assert saver["style"] == "matrix"
    assert saver["logo"] == {"recolor": False, "corner": True, "speed": "fast", "time": True}
    assert saver["matrix"] == {"color": "#FF0000", "time": False, "speed": "normal", "density": "dense",
                               "time_pos": "center", "time_size": "xl"}
    bad = carthing.normalize_config({"idle": {"saver": {"style": "toasters", "matrix": {"color": "green"}}}})
    assert bad["idle"]["saver"]["style"] == "clock" and bad["idle"]["saver"]["matrix"]["color"] == "#00FF41"


def test_pipes_options_are_kept_or_reset():
    saver = carthing.normalize_config({"idle": {"saver": {"style": "pipes", "pipes": {"joints": "ball", "speed": "fast", "time": 1}}}})
    assert saver["idle"]["saver"]["style"] == "pipes"
    assert saver["idle"]["saver"]["pipes"] == {"speed": "fast", "joints": "ball", "time": True}
    bad = carthing.normalize_config({"idle": {"saver": {"pipes": {"joints": "teapot"}}}})
    assert bad["idle"]["saver"]["pipes"]["joints"] == "mixed"
    assert "pipes" in [s["id"] for s in carthing.SAVER_STYLES]


def test_screensaver_clock_follows_widgets_until_set_apart():
    """U13: saved configs keep one face everywhere; the screensaver's own starts from it."""
    cfg = carthing.normalize_config({"clock": {"face": "flip", "color": "#FF4D4D", "accent": "#FFFFFF"}})
    assert cfg["clock"]["saver"] == {"separate": False, "face": "flip", "color": "#FF4D4D", "accent": "#FFFFFF"}
    own = carthing.normalize_config(
        {"clock": {"face": "flip", "saver": {"separate": True, "face": "analogue", "color": "#9fd8ff", "accent": "bad"}}}
    )
    assert own["clock"]["face"] == "flip"
    assert own["clock"]["saver"] == {"separate": True, "face": "analogue", "color": "#9FD8FF", "accent": "#C7BBA8"}
    assert carthing.normalize_config({"clock": {"saver": {"face": "nixie"}}})["clock"]["saver"]["face"] == "digital_bold"


def test_clock_tap_and_weather_widget():
    """U14: the Clock & weather widget does nothing on tap unless set; Weather is a widget."""
    assert carthing.default_config()["clock"]["tap"] == "none"
    assert carthing.normalize_config({"clock": {"tap": "weather"}})["clock"]["tap"] == "weather"
    assert carthing.normalize_config({"clock": {"tap": "dance"}})["clock"]["tap"] == "none"
    page = carthing.normalize_config({"pages": [{"widgets": [{"id": "weather", "size": "half"}, "clock"]}]})["pages"][0]
    assert page["widgets"] == [{"id": "weather", "size": "half"}, {"id": "clock", "size": "small"}]


def test_open_weather_is_allowed_for_older_allow_lists():
    old = carthing.normalize_config(carthing.default_config())
    old["allowed_actions"].remove("open:weather")
    old["actions_known"].remove("open:weather")
    assert "open:weather" in carthing.normalize_config(old)["allowed_actions"]
    old["actions_known"].append("open:weather")  # saved since: unticking sticks
    assert "open:weather" not in carthing.normalize_config(old)["allowed_actions"]


def test_music_section_normalised():
    cfg = carthing.normalize_config(
        {
            "music": {
                "presets": [
                    {"name": " Morning ", "uri": "https://open.spotify.com/intl-da/playlist/37i9dQZF1DXcBWIGoYBM5M?si=x",
                     "device": {"id": "abc123", "name": "Kitchen"}},
                    {"name": "Bad", "uri": "spotify:playlist:short", "device": {"id": "bad id!"}},
                    "junk",
                ],
                "default_device": {"id": "dev-1", "name": "Living room"},
                "dial_volume": False,
                "volume_step": 99,
            }
        }
    )
    music = cfg["music"]
    assert len(music["presets"]) == carthing.MUSIC_PRESETS
    assert music["presets"][0] == {"name": "Morning", "uri": "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M",
                                   "device": {"id": "abc123", "name": "Kitchen"}}
    assert music["presets"][1]["uri"] == "" and music["presets"][1]["device"]["id"] == ""
    assert music["presets"][3] == {"name": "", "uri": "", "device": {"id": "", "name": ""}}
    assert music["default_device"] == {"id": "dev-1", "name": "Living room"}
    assert music["dial_volume"] is False and music["saver_artwork"] is True and music["volume_step"] == 10
    assert carthing.normalize_config({})["music"] == carthing.default_music()


def test_music_saver_time_normalised():
    music = carthing.normalize_config({"music": {"saver_time": {"show": 0, "pos": "nowhere", "size": "xl", "backing": 1}}})["music"]
    assert music["saver_time"] == {"show": False, "pos": "top-right", "size": "xl", "backing": True}
    assert carthing.default_config()["music"]["saver_time"]["show"] is True
    defaults = carthing.editor_catalog()["color_defaults"]
    assert defaults["look.accent"] == carthing.SAND and defaults["clock.color"] == carthing.STONE_TEXT


def test_music_is_a_widget_and_live_line():
    assert "music" in carthing.WIDGET_IDS and "open:music" in carthing.ACTION_IDS
    cfg = carthing.normalize_config({"pages": [{"widgets": [{"id": "music", "size": "half"}]}], "idle": {"show": {"live_line": "music"}}})
    assert cfg["pages"][0]["widgets"] == [{"id": "music", "size": "half"}]
    assert cfg["idle"]["show"]["live_line"] == "music"


def test_clock_only_widget_in_catalog():
    assert "time" in carthing.WIDGET_IDS
    cfg = carthing.normalize_config({"pages": [{"widgets": [{"id": "time", "size": "full"}]}]})
    assert cfg["pages"][0]["widgets"] == [{"id": "time", "size": "full"}]


def test_audio_launcher_is_full_page_only():
    assert "audio" in carthing.WIDGET_IDS
    entry = next(w for w in carthing.WIDGETS if w["id"] == "audio")
    assert entry.get("sizes") == ["full"]
    cfg = carthing.normalize_config({"pages": [{"widgets": [{"id": "audio", "size": "small"}, "clock"]}]})
    # Audio always takes the page; clock is unplaced once the page is full.
    assert cfg["pages"][0]["widgets"] == [{"id": "audio", "size": "full"}]
    assert carthing.page_layout(cfg["pages"][0]["widgets"])["kind"] == "full"


def test_pocket_tank_is_full_page_only():
    assert "pocket_tank" in carthing.WIDGET_IDS
    assert "pocket_tank" in carthing.SAVER_STYLE_IDS
    assert "pocket_tank" in carthing.MINI_APP_IDS
    entry = next(w for w in carthing.WIDGETS if w["id"] == "pocket_tank")
    assert entry.get("sizes") == ["full"]
    cfg = carthing.normalize_config({"pages": [{"widgets": [{"id": "pocket_tank", "size": "small"}]}]})
    assert cfg["pages"][0]["widgets"] == [{"id": "pocket_tank", "size": "full"}]
    saver = next(s for s in carthing.SAVER_STYLES if s["id"] == "pocket_tank")
    assert saver["group"] == "info"
    assert carthing.SAVER_DEFAULTS["pocket_tank"]["time"] is False
    timed = carthing.normalize_config({"idle": {"saver": {"style": "pocket_tank", "pocket_tank": {"time": True}}}})
    assert timed["idle"]["saver"]["pocket_tank"]["time"] is True
    assert "open:pocket_tank" in carthing.ACTION_IDS
    assert "pocket_tank" not in carthing.LIVE_LINES


def test_pixelworld_is_full_page_only():
    assert "pixelworld" in carthing.WIDGET_IDS
    assert "pixelworld" in carthing.SAVER_STYLE_IDS
    entry = next(w for w in carthing.WIDGETS if w["id"] == "pixelworld")
    assert entry.get("sizes") == ["full"]
    cfg = carthing.normalize_config({"pages": [{"widgets": [{"id": "pixelworld", "size": "small"}]}]})
    assert cfg["pages"][0]["widgets"] == [{"id": "pixelworld", "size": "full"}]
    saver = next(s for s in carthing.SAVER_STYLES if s["id"] == "pixelworld")
    assert saver["group"] == "info"
    assert carthing.SAVER_DEFAULTS["pixelworld"]["title"] is False
    titled = carthing.normalize_config({"idle": {"saver": {"style": "pixelworld", "pixelworld": {"title": True}}}})
    assert titled["idle"]["saver"]["pixelworld"]["title"] is True


def test_music_expiry_six_months_states_and_override(tmp_path):
    from datetime import date

    carthing.configure_carthing(tmp_path)
    assert carthing.music_expiry() is None
    carthing.save_music_account("Alex", "u1")
    account = {**carthing.music_account(), "connected_at": "2026-08-31T09:00:00+00:00"}
    ex = carthing.music_expiry(account, today=date(2026, 10, 21))
    assert ex["expires_on"] == "2027-02-28" and ex["state"] == "ok" and not ex["set_by_admin"]
    assert carthing.music_expiry(account, today=date(2027, 2, 14))["state"] == "soon"
    assert carthing.music_expiry(account, today=date(2027, 2, 28))["state"] == "expired"
    assert carthing.music_expiry(account, error_code="invalid_grant", today=date(2026, 10, 21))["state"] == "revoked"

    carthing.mark_music_alert("soon", "2027-04-21")
    assert carthing.set_music_expiry("2027-05-01") == "2027-05-01"
    account = carthing.music_account()
    assert account["expires_on"] == "2027-05-01" and account["alerts"] == {}
    assert carthing.music_expiry(account)["set_by_admin"]
    with pytest.raises(ValueError):
        carthing.set_music_expiry("soon")
    assert carthing.set_music_expiry("") is None
    assert carthing.music_account()["expires_on"] is None

    carthing.set_music_expiry("2027-05-01")
    carthing.save_music_account("Alex", "u1")  # reconnecting starts a fresh 6 months
    assert carthing.music_account()["expires_on"] is None


def test_windows98_screensavers_options_are_kept_or_reset():
    raw = {
        "style": "maze",
        "starfield": {"speed": "fast", "density": "dense", "color": 1, "time": 1},
        "mystify": {"shapes": "3", "trail": "long", "speed": "slow"},
        "flowerbox": {"colors": "faces"},
        "maze": {"walls": "wood", "rat": 0, "time": True},
    }
    saver = carthing.normalize_config({"idle": {"saver": raw}})["idle"]["saver"]
    assert saver["style"] == "maze"
    assert saver["starfield"] == {"speed": "fast", "density": "dense", "color": True, "time": True}
    assert saver["mystify"] == {"speed": "slow", "shapes": 3, "trail": "long", "time": False}
    assert saver["flowerbox"] == {"speed": "normal", "colors": "faces", "time": False}
    assert saver["maze"] == {"speed": "normal", "walls": "wood", "rat": False, "time": True}
    bad = carthing.normalize_config({"idle": {"saver": {
        "mystify": {"shapes": 9, "trail": "endless"}, "flowerbox": {"colors": "plaid"}, "maze": {"walls": "cheese"},
    }}})["idle"]["saver"]
    assert bad["mystify"]["shapes"] == 3 and bad["mystify"]["trail"] == "normal"
    assert bad["flowerbox"]["colors"] == "checker" and bad["maze"]["walls"] == "brick"
    assert carthing.normalize_config({"idle": {"saver": {"mystify": {"shapes": "x"}}}})["idle"]["saver"]["mystify"]["shapes"] == 2


def test_every_screensaver_style_is_in_a_dropdown_group():
    groups = [g["id"] for g in carthing.SAVER_GROUPS]
    assert all(s["group"] in groups for s in carthing.SAVER_STYLES)
    win98 = [s["id"] for s in carthing.SAVER_STYLES if s["group"] == "win98"]
    assert win98 == ["pipes", "starfield", "mystify", "flowerbox", "maze"]
    cat = carthing.editor_catalog()
    assert cat["saver_groups"] and cat["saver_maze_walls"] and cat["saver_flower_colors"] and cat["saver_trails"]


def test_screensaver_time_position_and_size():
    saver = carthing.normalize_config({"idle": {"saver": {
        "time_pos": "top-center", "time_size": "large", "time_backing": 1,
        "matrix": {"time_pos": "bottom-left", "time_size": "medium"},
    }}})["idle"]["saver"]
    assert (saver["time_pos"], saver["time_size"], saver["time_backing"]) == ("top-center", "large", True)
    assert (saver["matrix"]["time_pos"], saver["matrix"]["time_size"]) == ("bottom-left", "medium")
    bad = carthing.normalize_config({"idle": {"saver": {"time_pos": "moon", "time_size": "huge"}}})["idle"]["saver"]
    assert (bad["time_pos"], bad["time_size"], bad["time_backing"]) == ("bottom-right", "small", False)


def test_header_default_and_page_override():
    cfg = carthing.normalize_config({"pages": [{"name": "A", "widgets": []}]})
    assert cfg["header"] == carthing.HEADER_DEFAULTS and "header" not in cfg["pages"][0]
    assert carthing.page_header(cfg, cfg["pages"][0]) == carthing.HEADER_DEFAULTS  # old configs look the same
    cfg = carthing.normalize_config({
        "header": {"mode": "auto", "hide_after_s": 10, "title": True, "dots": 0},
        "pages": [{"name": "A", "widgets": [], "header": {"mode": "off", "weather": False}}, {"name": "B", "widgets": []}],
    })
    assert cfg["header"] == {"mode": "auto", "hide_after_s": 10, "time": True, "title": True, "weather": True, "dots": False}
    assert carthing.page_header(cfg, cfg["pages"][0])["mode"] == "off"
    assert carthing.page_header(cfg, cfg["pages"][0])["weather"] is False
    assert carthing.page_header(cfg, cfg["pages"][1]) == cfg["header"]
    bad = carthing.normalize_config({"header": {"mode": "sometimes", "hide_after_s": 7}})["header"]
    assert (bad["mode"], bad["hide_after_s"]) == ("always", 5)


def test_now_playing_look_defaults_and_cleanup():
    cfg = carthing.normalize_config({})
    assert cfg["music"]["np"] == {"background": "glow", "controls": "always", "accent": "art", "edge": False}
    raw = {"music": {"np": {"background": "blur", "controls": "touch", "accent": "theme", "edge": 1}}}
    assert carthing.normalize_config(raw)["music"]["np"] == {"background": "blur", "controls": "touch", "accent": "theme", "edge": True}
    bad = {"music": {"np": {"background": "plaid", "controls": 7, "accent": None}}}
    assert carthing.normalize_config(bad)["music"]["np"] == {"background": "glow", "controls": "always", "accent": "art", "edge": False}
    cat = carthing.editor_catalog()
    assert [b["id"] for b in cat["np_backgrounds"]] == ["glow", "art", "blur", "theme"]
    assert [c["id"] for c in cat["np_controls"]] == ["always", "touch", "never"]
