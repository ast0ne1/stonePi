"""Season's Greetings (F30): a Christmas tree that fills up through December, a hanukkiah lit
night by night, and a daily thought. Ported from Adam's bridgething app (seasons-greeting).

Everything is decided here on the Pi; the panel only draws the scene it is given. "Local" values
are wall-clock ms: UTC ms shifted by the UTC offset, read back as if they were UTC.
"""

from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from typing import Any

DAY_MS = 86_400_000
HOUR_MS = 3_600_000

# The evening the first candle is lit (the eve of 25 Kislev), checked against the Hebrew calendar.
FIRST_CANDLE: dict[int, tuple[int, int]] = {
    2024: (12, 25), 2025: (12, 14), 2026: (12, 4), 2027: (12, 24), 2028: (12, 12),
    2029: (12, 1), 2030: (12, 20), 2031: (12, 9), 2032: (11, 27), 2033: (12, 16),
    2034: (12, 6), 2035: (12, 25), 2036: (12, 13), 2037: (12, 2), 2038: (12, 21),
    2039: (12, 11), 2040: (11, 29),
}
ORDINALS = ("", "First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
# A dev override for trying other days: CARTHING_SEASONS_AT=2026-12-20T19:30 (local time).
AT_ENV = "CARTHING_SEASONS_AT"

# One thought per day of December, 1 to 26.
CHRISTMAS = (
    "The season begins quietly. Before the lists and the lights, take one slow breath and notice what is already good.",
    "Kindness rarely needs a reason. Hold a door, learn a name, let someone go first today.",
    "Think of someone who shaped who you are. They may never know unless you tell them.",
    "Small rituals carry the most meaning: a shared meal, a phone call, a light left on for someone.",
    "Not everyone finds this season easy. A gentle word to someone on their own can be the warmest gift of all.",
    "Gratitude grows the more you look for it. Name three things today you would miss if they were gone.",
    "Patience is a present we give to strangers, in the queue, in traffic, on the other end of the phone.",
    "The best moments are rarely planned. Leave a little room in today for something unexpected.",
    "Listen more than you speak today. People feel most loved when they feel truly heard.",
    "Generosity is not measured by what it costs. Time and attention are worth more than anything wrapped.",
    "Forgiveness lightens two hearts at once. Is there something you are ready to set down?",
    "Look up tonight. The same stars have watched over every winter before this one.",
    "Halfway there. Slow down where you can; the days pass faster than the lights stay up.",
    "Thank the people whose work you rarely see: the drivers, the cleaners, the ones who keep things running.",
    "A home is made warm by the people in it, not the things. Who makes yours feel that way?",
    "Comparison quietly steals joy. Your celebration does not need to look like anyone else’s.",
    "Write down one memory from this year that you want to keep.",
    "Make room at the table. There is almost always space for one more.",
    "Give without keeping score. The giving is the gift.",
    "Children remember how we treated each other far longer than what we bought them.",
    "Every turning of the year is a chance to begin again, a little kinder than before.",
    "Reach out to someone you have lost touch with. A short message can bridge a long silence.",
    "Rest is not wasted time. Let yourself be still for a moment today.",
    "Whatever is finished or unfinished, let it be enough. Gather close tonight.",
    "May your day be full of warmth, your table full of friends, and your heart full of peace.",
    "The wrapping is gone but the warmth remains. Carry a little of this kindness into the new year.",
)
# Index 0 is the day the first candle waits for sunset, then one per night.
HANUKKAH = (
    "Tonight at sundown the first candle is lit. A season of light begins with a single small flame.",
    "The first light. One flame in the dark is enough to begin.",
    "Two candles. Light grows when it is shared; one flame lights another and loses nothing.",
    "Three candles. Remember those who kept faith when it was hard, and the quiet courage it took.",
    "Four candles, halfway. Small acts, repeated night after night, become something bright.",
    "Five candles. The lights are placed in the window to be seen. Let your kindness be seen too.",
    "Six candles. The oil was only meant to last a day. What in your life has quietly been more than enough?",
    "Seven candles. Make a little more light for someone else tonight.",
    "All eight burn together. May the light you have gathered stay with you through the year.",
)
EVERYDAY = (
    "Be gentle with yourself today. You are doing better than you think.",
    "A kind word costs nothing and can carry someone through their whole day.",
    "Notice the ordinary: morning light, a good cup of tea, someone’s laugh.",
    "Stay curious about other people. Everyone knows something you do not.",
    "Say thank you like you mean it, and mean it.",
    "Everyone you meet is carrying something you cannot see. Go easy.",
    "Progress, not perfection. One small step still counts.",
    "Call someone today just to ask how they are, and then really listen.",
    "Leave each place a little better than you found it.",
    "This moment is the only one we ever really have. Be here for it.",
    "Generosity is a habit. Practise it in small ways and it grows.",
    "Listen to understand, not to reply.",
    "Being right matters less than being kind.",
    "The people around you are the real treasure. Tell one of them so.",
)
# Everyday thoughts after the day's own, for the screensaver to turn to and taps on the widget.
EXTRA_THOUGHTS = 3


def _pick(items: tuple[str, ...], index: int) -> str:
    return items[index % len(items)]


# ── dates and the sun ─────────────────────────────────────────────────────────────────────


def day_num(year: int, month: int, day: int) -> int:
    return int(datetime(year, month, day, tzinfo=timezone.utc).timestamp() * 1000) // DAY_MS


def _date_of(num: int) -> datetime:
    return datetime.fromtimestamp(num * DAY_MS / 1000, tz=timezone.utc)


def sun_times(year: int, month: int, day: int, lat: float, lon: float) -> tuple[float, float] | None:
    """Sunrise and sunset in UTC ms (good to about a minute), or None when the sun never sets or rises."""
    rad = math.pi / 180
    j2000, unix_jd = 2451545, 2440587.5
    noon = datetime(year, month, day, 12, tzinfo=timezone.utc).timestamp() * 1000
    n = round(noon / DAY_MS + unix_jd - j2000)
    mean_noon = n - lon / 360
    m = (357.5291 + 0.98560028 * mean_noon) % 360
    c = 1.9148 * math.sin(m * rad) + 0.02 * math.sin(2 * m * rad) + 0.0003 * math.sin(3 * m * rad)
    lam = (m + c + 180 + 102.9372) % 360
    transit = j2000 + mean_noon + 0.0053 * math.sin(m * rad) - 0.0069 * math.sin(2 * lam * rad)
    sin_dec = math.sin(lam * rad) * math.sin(23.4397 * rad)
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = (math.sin(-0.833 * rad) - math.sin(lat * rad) * sin_dec) / (math.cos(lat * rad) * cos_dec)
    if cos_h < -1 or cos_h > 1:
        return None
    h = math.acos(cos_h) / rad / 360
    to_ms = lambda jd: (jd - unix_jd) * DAY_MS  # noqa: E731
    return to_ms(transit - h), to_ms(transit + h)


def _sun_of(num: int, offset_ms: int, opts: dict[str, Any], where: dict[str, Any]) -> tuple[float, float]:
    """Sunrise and sunset of a local day as local wall ms; the evening hour stands in without a place."""
    lat, lon = where.get("lat"), where.get("lon")
    if lat is not None and lon is not None:
        d = _date_of(num)
        t = sun_times(d.year, d.month, d.day, float(lat), float(lon))
        if t:
            return t[0] + offset_ms, t[1] + offset_ms
    start = num * DAY_MS
    return start + 6 * HOUR_MS, start + int(opts.get("evening_hour", 17)) * HOUR_MS


def _hanukkah(local_ms: int, num: int, offset_ms: int, opts: dict, where: dict) -> dict[str, int] | None:
    year = _date_of(num).year
    # A late-December start runs into January, so last year's can still be on.
    for y in (year - 1, year):
        md = FIRST_CANDLE.get(y)
        if not md:
            continue
        start = day_num(y, md[0], md[1])
        if num < start or num > start + 8:
            continue
        # The eighth day ends at nightfall.
        if num == start + 8 and local_ms >= _sun_of(num, offset_ms, opts, where)[1]:
            continue
        night = 0
        for k in range(8):
            if local_ms >= _sun_of(start + k, offset_ms, opts, where)[1]:
                night = k + 1
        return {"night": night, "start": start}
    return None


# ── what to show ──────────────────────────────────────────────────────────────────────────


def now_utc_ms() -> tuple[int, int, bool]:
    """(UTC ms, UTC offset ms, faked) on the Pi, or the CARTHING_SEASONS_AT local time for trying days."""
    now = datetime.now(timezone.utc).astimezone()
    offset_ms = int(now.utcoffset().total_seconds() * 1000) if now.utcoffset() else 0
    at = os.environ.get(AT_ENV, "").strip()
    if at:
        try:
            fake = datetime.fromisoformat(at if "T" in at else f"{at}T12:00")
            return int(fake.replace(tzinfo=timezone.utc).timestamp() * 1000) - offset_ms, offset_ms, True
        except ValueError:
            pass
    return int(now.timestamp() * 1000), offset_ms, False


def christmas_title(day: int) -> str:
    if day == 24:
        return "Christmas Eve"
    if day == 25:
        return "Merry Christmas"
    if day == 26:
        return "Season’s greetings"
    left = 25 - day
    return f"{left} days until Christmas"


def hanukkah_title(night: int) -> tuple[str, str]:
    if night == 0:
        return "Hanukkah begins tonight", "The first candle is lit at sundown"
    return "Happy Hanukkah", f"{ORDINALS[night]} night"


def season(opts: dict[str, Any], where: dict[str, Any] | None = None, utc_ms: int | None = None,
           offset_ms: int | None = None, pages: bool = False) -> dict[str, Any]:
    """The scene for now. ``active`` is False outside Christmas (1–26 December) and Hanukkah.

    ``next_ms`` (UTC) is when it changes next: midnight, sunset, sunrise, or the next turn.
    With ``pages`` (the widget) an active season also gets ``pages``: tree, hanukkiah and split,
    each a whole scene; a holiday that isn't on stands in as it looks before or after.
    """
    where = where or {}
    faked = False
    if utc_ms is None or offset_ms is None:
        utc_ms, offset_ms, faked = now_utc_ms()
    local_ms = utc_ms + offset_ms
    num = local_ms // DAY_MS
    d = _date_of(num)

    xmas = {"day": d.day, "progress": min(1.0, (d.day - 1) / 24)} if d.month == 12 and d.day <= 26 else None
    han = _hanukkah(local_ms, num, offset_ms, opts, where)
    rise, sunset = _sun_of(num, offset_ms, opts, where)
    evening = local_ms >= sunset or local_ms < rise

    changes = [(num + 1) * DAY_MS]
    changes += [t for t in (rise, sunset) if t > local_ms]
    turn_ms = int(opts.get("rotate_min", 5)) * 60_000
    overlap = opts.get("overlap", "auto")

    views = [v for v, on in (("christmas", xmas), ("hanukkah", han)) if on]
    if len(views) == 2 and overlap == "rotate":
        changes.append((utc_ms // turn_ms + 1) * turn_ms + offset_ms)
    next_ms = int(min(changes) - offset_ms)
    if faked:
        # A fixed made-up time never moves on: don't have the panel reload it every second.
        next_ms = int(datetime.now(timezone.utc).timestamp() * 1000) + DAY_MS
    base = {
        "active": bool(views),
        "next_ms": next_ms,
        "motion": bool(opts.get("motion", True)),
        "show_thought": bool(opts.get("thought", True)),
        "show_time": bool(opts.get("time", True)),
    }
    if not views:
        return {**base, "view": None, "back_on": _back_on(num)}

    if len(views) == 1:
        view = views[0]
    elif overlap in ("christmas", "hanukkah", "split"):
        view = overlap
    elif overlap == "rotate":
        view = "christmas" if (utc_ms // turn_ms) % 2 == 0 else "hanukkah"
    else:
        view = "hanukkah" if evening else "christmas"

    christmas = None
    if xmas:
        christmas = {
            "day": xmas["day"],
            "title": christmas_title(xmas["day"]),
            "festive": xmas["day"] >= 25,
            "tree": tree_scene(xmas["day"], xmas["progress"]),
        }
    hanukkah = None
    if han:
        title, sub = hanukkah_title(han["night"])
        hanukkah = {"night": han["night"], "title": title, "sub": sub, "menorah": menorah_scene(han["night"])}

    out: dict[str, Any] = {
        **base,
        "view": view,
        "date_line": f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}",
        "christmas": christmas,
        "hanukkah": hanukkah,
        **_view_text(view, xmas, han, num),
    }
    if pages:
        christmas = christmas or _christmas_stand_in(d, num)
        hanukkah = hanukkah or _hanukkah_stand_in(num)
        out["pages"] = [
            {**out, "view": v, "christmas": christmas, "hanukkah": hanukkah, **_view_text(v, xmas, han, num)}
            for v in PAGE_VIEWS
        ]
    return out


# The widget's pages, in tap order.
PAGE_VIEWS = ("christmas", "hanukkah", "split")


def _view_text(view: str, xmas: dict | None, han: dict | None, num: int) -> dict[str, Any]:
    """A view's thoughts (its holiday's first) and the note about the other holiday."""
    thoughts: list[str] = []
    if xmas and view in ("christmas", "split"):
        thoughts.append(CHRISTMAS[xmas["day"] - 1])
    if han and view in ("hanukkah", "split"):
        thoughts.append(HANUKKAH[han["night"]])
    thoughts += [_pick(EVERYDAY, num + i) for i in range(EXTRA_THOUGHTS)]
    note = None
    if view == "christmas" and han:
        note = f"Hanukkah · {ORDINALS[han['night']].lower()} night" if han["night"] else "Hanukkah begins tonight"
    elif view == "christmas" and xmas and xmas["day"] < 25:
        upcoming = _next_hanukkah(num)
        if upcoming is not None and upcoming <= 14:
            note = "Hanukkah begins " + _in_days(upcoming)
    elif view == "hanukkah" and xmas and xmas["day"] < 25:
        note = christmas_title(xmas["day"])
    return {"thoughts": thoughts, "note": note}


def _in_days(n: int) -> str:
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def _christmas_stand_in(d: datetime, num: int) -> dict[str, Any]:
    """The tree page while only Hanukkah is on: bare before December, dressed after the 26th."""
    if d.month in (12, 1):
        return {"day": None, "title": "Season’s greetings", "festive": False, "tree": tree_scene(26, 1.0)}
    left = day_num(d.year, 12, 25) - num
    return {"day": None, "title": f"{left} days until Christmas", "festive": False, "tree": tree_scene(0, 0.0)}


def _hanukkah_stand_in(num: int) -> dict[str, Any]:
    """The hanukkiah page while only Christmas is on: unlit, with when it begins (or that it's been)."""
    upcoming = _next_hanukkah(num)
    if upcoming is not None and upcoming <= 40:
        d = _date_of(num + upcoming)
        title, sub = "Hanukkah begins " + _in_days(upcoming), f"The first candle on {d.day} {MONTHS[d.month - 1]}"
    else:
        title, sub = "Hanukkah", "Eight nights of light"
    return {"night": 0, "title": title, "sub": sub, "menorah": menorah_scene(0)}


def _back_on(num: int) -> str:
    """When the next season starts: 1 December or Hanukkah's first day, whichever comes first."""
    year = _date_of(num).year
    dec1 = day_num(year, 12, 1)
    starts = [dec1 if dec1 > num else day_num(year + 1, 12, 1)]
    upcoming = _next_hanukkah(num)
    if upcoming is not None:
        starts.append(num + upcoming)
    d = _date_of(min(starts))
    return f"{d.day} {MONTHS[d.month - 1]}"


def _next_hanukkah(num: int) -> int | None:
    year = _date_of(num).year
    for y in (year, year + 1):
        md = FIRST_CANDLE.get(y)
        if md and day_num(y, md[0], md[1]) >= num:
            return day_num(y, md[0], md[1]) - num
    return None


# ── the tree (drawn in a 440×480 box) ─────────────────────────────────────────────────────


def _rng(seed: int):
    """mulberry32, as in the original, so every day draws the same tree."""
    state = seed & 0xFFFFFFFF

    def imul(a: int, b: int) -> int:
        return (a * b) & 0xFFFFFFFF

    def nxt() -> float:
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = imul(state ^ (state >> 15), state | 1)
        t ^= (t + imul(t ^ (t >> 7), t | 61)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296

    return nxt


CX = 220
TIERS = (
    {"top": 240, "bottom": 395, "hw": 185},
    {"top": 175, "bottom": 318, "hw": 150},
    {"top": 115, "bottom": 240, "hw": 112},
    {"top": 68, "bottom": 162, "hw": 72},
)


def _inside(x: float, y: float, margin: float) -> bool:
    for t in TIERS:
        if y < t["top"] + 14 or y > t["bottom"] - 6:
            continue
        half = t["hw"] * (y - t["top"]) / (t["bottom"] - t["top"])
        if abs(x - CX) < half * margin:
            return True
    return False


def _scatter(seed: int, count: int, min_dist: float, margin: float) -> list[tuple[float, float]]:
    r = _rng(seed)
    pts: list[tuple[float, float]] = []
    tries = 0
    while len(pts) < count and tries < 20000:
        tries += 1
        x = CX - 190 + r() * 380
        y = 80 + r() * 315
        if not _inside(x, y, margin):
            continue
        if any((px - x) ** 2 + (py - y) ** 2 < min_dist**2 for px, py in pts):
            continue
        pts.append((x, y))
    return pts


# The lights run in four groups that take turns, so they chase round the tree.
CHASE = 4
LIGHT_COLORS = ("#ffd36b", "#ff7a6b", "#7cc8ff", "#a6f08a", "#ffa3e3", "#fff3c4")
BAUBLE_COLORS = ("#d8343f", "#e6b84a", "#c9d3e0", "#3f7fd8", "#b0336f", "#e6b84a")
LIGHTS = [
    {"x": round(x, 1), "y": round(y, 1), "c": LIGHT_COLORS[i % len(LIGHT_COLORS)], "g": i % CHASE}
    for i, (x, y) in enumerate(_scatter(7, 54, 19, 0.88))
]
BAUBLES = [
    {"x": round(x, 1), "y": round(y, 1), "c": BAUBLE_COLORS[i % len(BAUBLE_COLORS)], "r": 7 + (i % 3), "g": i % 3}
    for i, (x, y) in enumerate(_scatter(31, 22, 30, 0.8))
]


def _garland(i: int) -> str:
    t = TIERS[i]
    y = t["top"] + (t["bottom"] - t["top"]) * 0.62
    half = t["hw"] * (y - t["top"]) / (t["bottom"] - t["top"]) * 0.86
    return f"M{CX - half:.1f},{y - 6:.1f} Q{CX},{y + 26:.1f} {CX + half:.1f},{y - 6:.1f}"


# Strands of beads hung across a tier, in the order they go up.
GARLANDS = [_garland(i) for i in (1, 2, 0, 3)]
PRESENT_COLORS = (
    ("#c8323c", "#f2d27a"), ("#2f6f4f", "#f4efe6"), ("#3a5fb0", "#e9c46a"),
    ("#e6b84a", "#b0262f"), ("#7a3fa0", "#f4efe6"), ("#f2ede4", "#c8323c"),
)


def _box(x: float, base: float, w: float, h: float, i: int) -> dict[str, Any]:
    c, rib = PRESENT_COLORS[i % len(PRESENT_COLORS)]
    return {"x": x, "left": x - w / 2, "top": base - h, "w": w, "h": h, "c": c, "rib": rib,
            "lid": round(h * 0.18, 1), "band": round(base - h + h * 0.45, 1)}


# In drawing order: back row, stacked ones, then the front row.
PRESENTS = [
    _box(175, 440, 46, 36, 0), _box(265, 440, 52, 30, 1), _box(118, 440, 40, 44, 2),
    _box(320, 440, 44, 38, 3), _box(70, 440, 48, 28, 4), _box(370, 440, 40, 46, 5),
    _box(30, 442, 34, 30, 2), _box(412, 442, 30, 26, 0), _box(176, 404, 32, 24, 3),
    _box(120, 396, 28, 22, 5), _box(318, 402, 30, 20, 0), _box(265, 410, 34, 22, 4),
    _box(370, 394, 26, 24, 1), _box(177, 380, 22, 18, 1), _box(222, 456, 38, 24, 2),
    _box(140, 458, 34, 22, 3), _box(305, 459, 38, 22, 5),
]
# A stacked present only arrives after the one under it.
ARRIVAL = (0, 1, 2, 3, 14, 4, 5, 8, 15, 9, 16, 10, 6, 7, 11, 12, 13)


def _star(cx: float, cy: float, r: float) -> str:
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append(f"{cx + math.cos(a) * rr:.1f},{cy + math.sin(a) * rr:.1f}")
    return " ".join(pts)


def _rays(cx: float, cy: float) -> str:
    """Eight thin rays behind the lit star, long and short in turn; the panel turns them slowly."""
    pts = []
    for i in range(8):
        a = -math.pi / 2 + i * math.pi / 4
        r = 54 if i % 2 == 0 else 36
        for da, rr in ((-0.05, 10), (0, r), (0.05, 10)):
            pts.append(f"{cx + math.cos(a + da) * rr:.1f},{cy + math.sin(a + da) * rr:.1f}")
    return " ".join(pts)


def tree_scene(day: int, progress: float) -> dict[str, Any]:
    lights = LIGHTS[: 16 + round(progress * (len(LIGHTS) - 16))]
    shown = set(ARRIVAL[: round(progress * len(PRESENTS))])
    star_lit = day >= 24
    return {
        "tiers": [
            f"M{CX},{t['top']} L{CX + t['hw']},{t['bottom']} Q{CX},{t['bottom'] + 20} {CX - t['hw']},{t['bottom']} Z"
            for t in TIERS
        ],
        "warmth": round(0.08 + progress * 0.16, 3),
        "garlands": GARLANDS[: min(4, math.floor(progress * 4.6))],
        "baubles": BAUBLES[: round(progress * len(BAUBLES))],
        "light_groups": [[light for light in lights if light["g"] == g] for g in range(CHASE)],
        "presents": [b for i, b in enumerate(PRESENTS) if i in shown],
        "star_lit": star_lit,
        "star": _star(CX, 58, 26 if star_lit else 20),
        "rays": _rays(CX, 58),
    }


# ── the hanukkiah (same 440×480 box) ──────────────────────────────────────────────────────

CUP_Y = 262
SHAMASH_CUP_Y = 186
CANDLE_H = 58
RADII = (176, 132, 88, 44)
# Holder 0 is the far left; night one's candle goes on the far right.
HOLDERS = [CX - r for r in RADII] + [CX + r for r in reversed(RADII)]


def menorah_scene(night: int) -> dict[str, Any]:
    holders = []
    for i, x in enumerate(HOLDERS):
        # Before the first sundown the first candle already waits in its place.
        placed = i >= 8 - max(1, night)
        lit = i >= 8 - night
        # The newest candle is lit first, so lighting runs left to right across the lit ones.
        order = i - (8 - night)
        holders.append({
            "x": x, "placed": placed, "lit": lit, "color": "#eef3ff" if i % 2 else "#cfe0ff",
            "delay": round(1.3 + order * 0.55, 2), "flicker": round(1.1 + (i % 4) * 0.17, 2),
            "phase": round((i * 0.29) % 1.1, 2),
        })
    return {
        "holders": holders,
        "arms": [f"M{CX - r},{CUP_Y + 8} A{r},{r * 0.72:.1f} 0 0 0 {CX + r},{CUP_Y + 8}" for r in RADII],
        "warmth": round(0.05 + night * 0.025, 3),
        "shamash_lit": night > 0,
        "cup_y": CUP_Y,
        "shamash_cup_y": SHAMASH_CUP_Y,
        "candle_h": CANDLE_H,
        "cx": CX,
    }


# ── snow (25 and 26 December) ─────────────────────────────────────────────────────────────


def _flakes() -> list[dict[str, Any]]:
    r = _rng(5)
    out = []
    for i in range(20):
        out.append({
            "left": round(r() * 800), "size": round(2 + r() * 4, 1), "dur": round(7 + r() * 8, 1),
            "delay": round(-r() * 15, 1), "drift": "abc"[i % 3],
        })
    return out


FLAKES = _flakes()


TWINKLE = 6


def _stars() -> list[list[dict[str, float]]]:
    """Small stars in six groups, each twinkling to its own beat, plus a few bright sparkles."""
    r = _rng(99)
    groups: list[list[dict[str, float]]] = [[] for _ in range(TWINKLE)]
    for i in range(72):
        groups[i % TWINKLE].append({"x": round(r() * 800, 1), "y": round(r() * 320, 1), "s": round(0.6 + r() * 1.3, 2)})
    return groups


STARS = {
    "groups": _stars(),
    "sparkles": [
        {"x": x, "y": y, "s": s, "delay": d}
        # Clear of the text panel (single view) and the two labels (split view), on the full
        # screen and in the widget (which crops the sky's top and bottom).
        for x, y, s, d in ((96, 62, 9, 0), (760, 104, 7, -3.1), (402, 40, 8, -0.8), (30, 210, 6, -2.4))
    ],
}
