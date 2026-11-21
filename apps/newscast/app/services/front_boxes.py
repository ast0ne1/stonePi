"""Side boxes for the front page (F25 §5): weather, What's on, sport, reminders, price alerts.

Each box reads another StonePi app through its signed agent endpoint (the same
``POST /api/internal/agent`` AgentLink uses), as the signed-in person. A box shows only
when its app is in the person's StonePi apps, the call answers within ~1.5 s, and there is
something to show; otherwise it is left out and the page still loads. Always current data,
never stored with a paper.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta
from typing import Any, Callable

import httpx
from sqlalchemy.orm import Session

from app.services import user_settings as user_settings_service

logger = logging.getLogger("newscast.front_boxes")

AGENT_PATH = "/api/internal/agent"
BUDGET_S = 1.5
CACHE_S = 60
BOX_MAX = 5

# key, label, app it reads (None = weather, for everyone), tool, params, on by default
BOXES: tuple[tuple[str, str, str | None, str, dict, bool], ...] = (
    ("weather", "Weather", "notify", "get_weather", {}, True),
    ("events", "What's on", "eventtrakr", "get_events", {"days": 2}, True),
    ("sport", "Sport", "sportguide", "get_my_teams", {}, False),
    ("reminders", "Reminders", "pinboard", "get_reminders", {}, False),
    ("prices", "Price alerts", "pricewatch", "get_price_alerts", {}, False),
)
BOX_KEYS = tuple(row[0] for row in BOXES)
BOX_LABELS = {row[0]: row[1] for row in BOXES}
# Box headers on Paper / back issues, so current data doesn't read as part of the issue.
CURRENT_LABELS = {
    "weather": "Weather now",
    "events": "What's on today",
    "sport": "Sport today",
    "reminders": "Reminders today",
    "prices": "Price alerts now",
}
BOX_APP_NAMES = {
    "weather": "Notify",
    "events": "EventTrakr",
    "sport": "SportGuide",
    "reminders": "Pinboard",
    "prices": "PriceWatch",
}

_pool = ThreadPoolExecutor(max_workers=5, thread_name_prefix="front-boxes")
_client = httpx.Client(timeout=httpx.Timeout(BUDGET_S, connect=0.5))
_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_cache_lock = threading.Lock()


# ── Settings ─────────────────────────────────────────────────────────────────────────


def box_settings(db: Session, user_id: int) -> list[dict]:
    """Every box in this person's order: [{key, label, app, on}]. Stored as
    ``front_boxes`` = "weather:1,events:1,sport:0,…"; new boxes join at the end, off."""
    raw = (user_settings_service.get_value(db, user_id, "front_boxes") or "").strip()
    defaults = {row[0]: row[5] for row in BOXES}
    order: list[str] = []
    state: dict[str, bool] = {}
    if raw:
        for part in raw.split(","):
            key, _, flag = part.strip().partition(":")
            if key in defaults and key not in state:
                order.append(key)
                state[key] = flag.strip() == "1"
    for key in BOX_KEYS:
        if key not in state:
            order.append(key)
            state[key] = defaults[key] if not raw else False
    return [{"key": key, "label": BOX_LABELS[key], "app": BOX_APP_NAMES[key], "on": state[key]} for key in order]


def save_box_settings(db: Session, user_id: int, order: list[str], enabled: set[str]) -> None:
    keys = [key for key in order if key in BOX_KEYS]
    keys = list(dict.fromkeys(keys)) + [key for key in BOX_KEYS if key not in keys]
    value = ",".join(f"{key}:{'1' if key in enabled else '0'}" for key in keys)
    user_settings_service.set_value(db, user_id, "front_boxes", value)


# ── Calls ────────────────────────────────────────────────────────────────────────────


def _session_secret() -> str:
    from app.auth import _platform_session_secret

    return _platform_session_secret()


def _port(app_id: str) -> int | None:
    try:
        from stonepi_auth import app_by_id
    except ImportError:
        return None
    item = app_by_id(app_id)
    return int(item["port"]) if item and item.get("port") else None


def call_app(app_id: str, tool: str, platform_user_id: str, params: dict | None = None) -> dict | None:
    """One signed agent read, or None when the app doesn't answer in time."""
    secret = _session_secret()
    port = _port(app_id)
    if not secret or not port or not platform_user_id:
        return None
    key = (app_id + ":" + tool, platform_user_id)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_S:
        return hit[1]
    from stonepi_auth.internal import sign_internal_v2

    body = json.dumps({"tool": tool, "user": platform_user_id, "params": params or {}}).encode()
    headers = {"Content-Type": "application/json", **sign_internal_v2(secret, "POST", AGENT_PATH, body)}
    try:
        response = _client.post(f"http://127.0.0.1:{port}{AGENT_PATH}", content=body, headers=headers)
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.info("front box %s %s: %s", app_id, tool, exc)
        return None
    if response.status_code != 200 or not data.get("ok") or not isinstance(data.get("payload"), dict):
        return None
    payload = data["payload"]
    with _cache_lock:
        _cache[key] = (now, payload)
    return payload


# ── Shaping ──────────────────────────────────────────────────────────────────────────


def _temp(value: Any, unit: str) -> str:
    if value is None or value == "":
        return ""
    return f"{value}{unit[:1] if unit.startswith('°') else ''}"


def shape_weather(data: dict) -> dict | None:
    if not data.get("configured") or data.get("unavailable"):
        return None
    unit = str((data.get("units") or {}).get("temperature") or "°C")
    now = data.get("now") or {}
    today = data.get("today") or {}
    if now.get("temp") is None and not today:
        return None
    days = []
    for day in (data.get("next_days") or [])[:3]:
        name = str(day.get("day") or "")
        days.append(
            {
                "name": name[:3],
                "high": _temp(day.get("high"), unit),
                "low": _temp(day.get("low"), unit),
                "conditions": str(day.get("conditions") or ""),
            }
        )
    now_temp = _temp(now.get("temp"), unit)
    conditions = str(now.get("conditions") or today.get("conditions") or "")
    place = str(data.get("place") or "")
    return {
        "place": place,
        "now": now_temp,
        "conditions": conditions,
        "high": _temp(today.get("high"), unit),
        "low": _temp(today.get("low"), unit),
        "rain": today.get("rain_chance_pct"),
        "days": days,
        "ear": " ".join(part for part in (now_temp, conditions) if part) + (f", {place}" if place else ""),
    }


def shape_events(data: dict, *, today: date | None = None) -> dict | None:
    day0 = today or date.today()
    day1 = day0 + timedelta(days=1)
    rows = []
    for event in data.get("events") or []:
        start = str(event.get("start") or "")
        try:
            when = datetime.fromisoformat(start)
        except ValueError:
            continue
        if when.date() not in (day0, day1):
            continue
        rows.append(
            {
                "title": str(event.get("title") or "")[:120],
                "day": "Today" if when.date() == day0 else "Tomorrow",
                "time": when.strftime("%H:%M"),
                "location": str(event.get("location") or "")[:80],
            }
        )
    rows = rows[:BOX_MAX]
    return {"events": rows} if rows else None


def shape_sport(data: dict, *, today: date | None = None) -> dict | None:
    day0 = today or date.today()
    rows = []
    for team in data.get("teams") or []:
        nxt = team.get("next") or {}
        start = str(nxt.get("start") or "")
        try:
            when = datetime.fromisoformat(start)
        except ValueError:
            continue
        if when.date() < day0 or when.date() > day0 + timedelta(days=6):
            continue
        rows.append(
            {
                "team": str(team.get("team") or ""),
                "title": str(nxt.get("title") or ""),
                "when": "Today " + when.strftime("%H:%M") if when.date() == day0 else when.strftime("%a %H:%M"),
                "on_now": bool(nxt.get("on_now")),
                "channels": ", ".join(str(c) for c in (nxt.get("channels") or [])[:2]),
                "today": when.date() == day0,
                "_sort": when.isoformat(),
            }
        )
    rows.sort(key=lambda row: row["_sort"])
    for row in rows:
        row.pop("_sort", None)
    rows = rows[:BOX_MAX]
    return {"games": rows} if rows else None


def shape_reminders(data: dict, *, today: date | None = None) -> dict | None:
    day0 = (today or date.today()).isoformat()
    rows = [
        {"text": str(rem.get("text") or ""), "overdue": bool(rem.get("overdue")), "label": str(rem.get("due_label") or "")}
        for rem in data.get("reminders") or []
        if rem.get("overdue") or str(rem.get("due") or "") == day0
    ][:BOX_MAX]
    return {"reminders": rows} if rows else None


def shape_prices(data: dict) -> dict | None:
    rows = []
    for watch in data.get("watches") or []:
        deal = watch.get("deal")
        if watch.get("status") != "strike_found" or not isinstance(deal, dict):
            continue
        rows.append(
            {
                "product": str(watch.get("product") or ""),
                "price": str(deal.get("price") or ""),
                "shop": str(deal.get("shop") or ""),
                "target": str(watch.get("target") or ""),
            }
        )
    rows = rows[:BOX_MAX]
    return {"deals": rows} if rows else None


SHAPERS: dict[str, Callable[[dict], dict | None]] = {
    "weather": shape_weather,
    "events": shape_events,
    "sport": shape_sport,
    "reminders": shape_reminders,
    "prices": shape_prices,
}


def load_boxes(
    db: Session,
    user_id: int,
    platform_user,
    *,
    current_labels: bool = False,
    caller: Callable[[str, str, str, dict], dict | None] | None = None,
) -> list[dict]:
    """The boxes to show, in the person's order: [{key, label, data}]. Empty without a
    StonePi sign-in (no platform user to answer for)."""
    if platform_user is None:
        return []
    puid = str(getattr(platform_user, "user_id", "") or "")
    if not puid:
        return []
    call = caller or call_app
    specs = {row[0]: row for row in BOXES}
    wanted = []
    for item in box_settings(db, user_id):
        if not item["on"]:
            continue
        _key, _label, app_id, tool, params, _default = specs[item["key"]]
        if app_id != "notify" and not platform_user.can_access(app_id):
            continue
        wanted.append((item["key"], app_id, tool, params))
    if not wanted:
        return []
    futures = {key: _pool.submit(call, app_id, tool, puid, params) for key, app_id, tool, params in wanted}
    wait(list(futures.values()), timeout=BUDGET_S + 0.3)
    out = []
    for key, _app_id, _tool, _params in wanted:
        future = futures[key]
        if not future.done():
            continue
        try:
            payload = future.result()
        except Exception:  # noqa: BLE001 - one app down leaves the rest of the page
            continue
        if not payload:
            continue
        try:
            shaped = SHAPERS[key](payload)
        except Exception:  # noqa: BLE001
            logger.exception("front box %s shaping failed", key)
            continue
        if shaped:
            label = CURRENT_LABELS[key] if current_labels else BOX_LABELS[key]
            out.append({"key": key, "label": label, "data": shaped})
    return out
