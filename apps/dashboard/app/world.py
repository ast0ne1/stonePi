"""Pixel World (F19): cached town state for Dashboard /world.

Builds one ``state.json`` from each launcher app's loopback ``/api/display``, the
health rollup and short-lived events (diff vs the previous snapshot). Settings and
the kiosk display token live in ``DATA_DIR/world.json``.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from stonepi_auth import APP_CATALOG, LAUNCHER_APP_IDS, app_by_id

from app.config import DATA_DIR

logger = logging.getLogger("stonepi.dashboard.world")

STORE_NAME = "world.json"
REFRESH_INTERVAL_S = 60.0
DISPLAY_TIMEOUT_S = 2.0
SUCCESS_HOLD_S = 3.0
EVENT_HOLD_S = 8.0
TOKEN_COOKIE = "sp_world"
WORLD_REFRESH_PATH = "/api/internal/world/refresh"

# Beacon states from the creative brief §7 / Part B3.
STATES = ("idle", "active", "success", "attention", "error")

# Slot names must match ideation/pixel-world-creative-brief.md §8.
PLOT_SLOTS: dict[str, tuple[str, ...]] = {
    "hub": ("devices", "jobs"),
    "newscast": ("news_wall", "briefing"),
    "eventtrakr": ("poster_board", "calendar"),
    "pricescout": ("offer_board", "shelf"),
    "pricewatch": ("screens", "alarm"),
    "pinboard": ("cork_wall", "reminders"),
    "sportguide": ("scoreboard", "fixtures"),
    "fileserve": ("racks", "dock"),
    "studio": ("workbench", "projects"),
    "library": ("shelves",),
    "ripple": ("outbox", "faraway"),
    "radio": ("on_air", "presets"),
}

HUB_ACCENT = "#16191B"

# Relative piece-frame indices (Aseprite tag local index → Sheet.sprite i).
# Names match the v1.2 brief; state.json always emits ints so the canvas never
# has to guess.
PIECE_FRAMES: dict[str, dict[str, int]] = {
    "screen-small": {"off": 0, "on": 1, "fault": 2},
    "watch": {"off": 0, "on": 1, "fault": 2},
    "cog": {"idle": 0, "spin": 1},
    "paper": {"none": 0, "ready": 1},
    "bell": {"still": 0, "ringing": 1, "raised": 1},
    "machine": {"idle": 0, "busy": 1},
    "lamp": {"off": 0, "on": 1, "idle": 0, "live": 1},
    "window-far": {"night": 0, "dawn": 1, "day": 2, "dusk": 3},
}

_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "reduced_motion": False,
    "surfaces": {"homepage": True, "carthing": False},
    "embed_origins": [],
    "token_hash": "",
    "owner_user_id": "",
    "owner_username": "",
    "owner_apps": [],
    "token_minted_at": "",
}

EMBED_HELPER = Path("/usr/local/sbin/stonepi-world-embed-helper")
# http://host or https://host:port — no path (matches the helper).
_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9._-]+(?::[0-9]{1,5})?$")

_lock = threading.RLock()
_settings: dict[str, Any] | None = None
_raw_cache: dict[str, Any] = {"at": 0.0, "plots": {}, "summary": "", "updated": None}
_prev_fingerprints: dict[str, str] = {}
_success_until: dict[str, float] = {}
_pending_events: dict[str, list[dict[str, Any]]] = {}
_thread: threading.Thread | None = None
_stop = threading.Event()
_wake = threading.Event()
_http = httpx.Client(timeout=DISPLAY_TIMEOUT_S)


def _store_path() -> Path:
    return Path(DATA_DIR) / STORE_NAME


def _mint_flash_path() -> Path:
    return Path(DATA_DIR) / "world-mint-flash.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def piece_frame(piece: str, name: str, *, default: int = 0) -> int:
    """Map a brief frame name (or int) to the tag-local index the canvas uses."""
    if isinstance(name, bool):
        return int(name)
    if isinstance(name, (int, float)):
        return max(0, int(name))
    key = str(name or "").strip().lower()
    if not key:
        return default
    if key.isdigit():
        return int(key)
    return int(PIECE_FRAMES.get(piece, {}).get(key, default))


def stash_mint_flash(token: str) -> None:
    """One-shot plaintext token for the Settings page (never put in a redirect URL)."""
    path = _mint_flash_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"token": str(token or ""), "at": _now_iso()}, indent=2) + "\n",
        encoding="utf-8",
    )


def take_mint_flash() -> str:
    """Return and delete a stashed mint token (empty if none / expired)."""
    path = _mint_flash_path()
    if not path.is_file():
        return ""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        token = str((raw or {}).get("token") or "")
    except (OSError, ValueError):
        token = ""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    return token


def clear_mint_flash() -> None:
    try:
        _mint_flash_path().unlink(missing_ok=True)
    except OSError:
        pass


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def token_ok(token: str, token_hash: str) -> bool:
    if not token or not token_hash:
        return False
    return hmac.compare_digest(hash_token(token), token_hash)


MAX_EMBED_ORIGINS = 10  # the helper refuses more


def _origin_of(raw: str) -> str | None:
    """scheme://host[:port] of an http(s) address, or None. A pasted page address keeps only
    its origin (``http://h:3000/#world`` → ``http://h:3000``): that is all the browser compares."""
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        parsed = urlparse(text)
        port = parsed.port
    except ValueError:
        return None
    host = parsed.hostname or ""
    if parsed.scheme not in ("http", "https") or not host:
        return None
    rebuilt = f"{parsed.scheme}://{host}:{port}" if port else f"{parsed.scheme}://{host}"
    return rebuilt if _ORIGIN_RE.match(rebuilt) else None


def parse_embed_origins(value: Any) -> tuple[list[str], list[str]]:
    """(unique origins, entries that are not http(s) addresses) from a list or a
    newline/space/comma-separated string."""
    if value is None:
        return [], []
    if isinstance(value, str):
        parts = re.split(r"[\s,]+", value.strip())
    elif isinstance(value, (list, tuple)):
        parts = [str(v) for v in value]
    else:
        return [], []
    out: list[str] = []
    bad: list[str] = []
    seen: set[str] = set()
    for raw in parts:
        text = str(raw or "").strip()
        if not text:
            continue
        origin = _origin_of(text)
        if origin is None:
            bad.append(text)
            continue
        if origin not in seen:
            seen.add(origin)
            out.append(origin)
    return out, bad


def normalize_embed_origins(value: Any) -> list[str]:
    """Unique valid origins (stored settings); anything that is not an address is skipped."""
    return parse_embed_origins(value)[0]


LIVE_EMBED_CONF = Path("/etc/nginx/snippets/stonepi-world-embed.conf")
_LIVE_ANCESTORS_RE = re.compile(r'add_header\s+Content-Security-Policy\s+"[^"]*?frame-ancestors\s+([^;"]*)')


def live_embed_origins(path: Path | None = None) -> list[str] | None:
    """Origins nginx is serving now (from the snippet the helper writes), or None when the
    file is missing or unreadable (run-dev, or an install from before the snippets)."""
    try:
        text = (path or LIVE_EMBED_CONF).read_text(encoding="utf-8")
    except OSError:
        return None
    match = _LIVE_ANCESTORS_RE.search(text)
    if not match:
        return None
    return normalize_embed_origins([p for p in match.group(1).split() if p != "'self'"])


def _normalize(raw: dict[str, Any] | None) -> dict[str, Any]:
    data = dict(_DEFAULTS)
    if not isinstance(raw, dict):
        return data
    data["enabled"] = bool(raw.get("enabled", True))
    data["reduced_motion"] = bool(raw.get("reduced_motion", False))
    surfaces = raw.get("surfaces") if isinstance(raw.get("surfaces"), dict) else {}
    data["surfaces"] = {
        "homepage": bool(surfaces.get("homepage", True)),
        "carthing": bool(surfaces.get("carthing", False)),
    }
    data["embed_origins"] = normalize_embed_origins(raw.get("embed_origins"))
    data["token_hash"] = str(raw.get("token_hash") or "")
    data["owner_user_id"] = str(raw.get("owner_user_id") or "")
    data["owner_username"] = str(raw.get("owner_username") or "")
    apps = raw.get("owner_apps")
    data["owner_apps"] = [str(a) for a in apps if str(a) in LAUNCHER_APP_IDS] if isinstance(apps, list) else []
    data["token_minted_at"] = str(raw.get("token_minted_at") or "")
    return data


def load_settings() -> dict[str, Any]:
    global _settings
    with _lock:
        if _settings is not None:
            return copy.deepcopy(_settings)
        path = _store_path()
        raw: dict[str, Any] | None = None
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                raw = loaded if isinstance(loaded, dict) else None
            except (OSError, ValueError):
                logger.warning("Could not read %s; using defaults", path)
        _settings = _normalize(raw)
        return copy.deepcopy(_settings)


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    global _settings
    with _lock:
        current = _normalize(_settings if _settings is not None else load_settings())
        if "enabled" in patch:
            current["enabled"] = bool(patch["enabled"])
        if "reduced_motion" in patch:
            current["reduced_motion"] = bool(patch["reduced_motion"])
        if "surfaces" in patch and isinstance(patch["surfaces"], dict):
            current["surfaces"] = {
                "homepage": bool(patch["surfaces"].get("homepage", current["surfaces"]["homepage"])),
                "carthing": bool(patch["surfaces"].get("carthing", current["surfaces"]["carthing"])),
            }
        if "embed_origins" in patch:
            current["embed_origins"] = normalize_embed_origins(patch["embed_origins"])
        for key in ("token_hash", "owner_user_id", "owner_username", "token_minted_at"):
            if key in patch:
                current[key] = str(patch[key] or "")
        if "owner_apps" in patch:
            apps = patch["owner_apps"]
            current["owner_apps"] = (
                [str(a) for a in apps if str(a) in LAUNCHER_APP_IDS] if isinstance(apps, list) else []
            )
        path = _store_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        _settings = current
        return copy.deepcopy(current)


def mint_token(*, user_id: str, username: str, apps: list[str] | None = None) -> tuple[str, dict[str, Any]]:
    """Mint a fresh kiosk token (old one stops working). Returns plaintext once."""
    token = secrets.token_urlsafe(24)
    settings = save_settings(
        {
            "token_hash": hash_token(token),
            "owner_user_id": str(user_id or ""),
            "owner_username": str(username or ""),
            "owner_apps": list(apps or []),
            "token_minted_at": _now_iso(),
        }
    )
    stash_mint_flash(token)
    return token, settings


def revoke_token() -> dict[str, Any]:
    clear_mint_flash()
    return save_settings(
        {
            "token_hash": "",
            "owner_user_id": "",
            "owner_username": "",
            "owner_apps": [],
            "token_minted_at": "",
        }
    )


def kiosk_surface_allowed(settings: dict[str, Any] | None = None) -> bool:
    """Homepage kiosk iframe (?display=) is allowed only when that surface is on."""
    data = settings or load_settings()
    surfaces = data.get("surfaces") if isinstance(data.get("surfaces"), dict) else {}
    return bool(surfaces.get("homepage"))


def settings_public(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    data = settings or load_settings()
    origins = list(data.get("embed_origins") or [])
    return {
        "enabled": bool(data.get("enabled")),
        "reduced_motion": bool(data.get("reduced_motion")),
        "surfaces": dict(data.get("surfaces") or {}),
        "embed_origins": origins,
        "embed_origins_text": "\n".join(origins),
        "has_token": bool(data.get("token_hash")),
        "owner_username": str(data.get("owner_username") or ""),
        "token_minted_at": str(data.get("token_minted_at") or ""),
    }


def embed_helper_available() -> bool:
    return EMBED_HELPER.is_file() and os.access(EMBED_HELPER, os.X_OK)


def apply_embed_origins(origins: list[str] | None = None) -> tuple[bool, str]:
    """Write nginx frame-ancestors via the root helper. No-op on Windows run-dev."""
    cleaned = normalize_embed_origins(origins if origins is not None else load_settings().get("embed_origins"))
    if not embed_helper_available():
        if Path("/opt/stonepi").is_dir():
            return False, "World embed helper is not installed on this Pi. Re-run the overlay or install."
        return True, "saved (nginx helper not on this machine)"
    try:
        result = subprocess.run(
            ["sudo", "-n", str(EMBED_HELPER), "apply", *cleaned],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("world embed helper failed: %s", exc)
        return False, "Could not update the Homepage embed allowlist on nginx."
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "").strip() or f"exit {result.returncode}"
        logger.warning("world embed helper exit %s: %s", result.returncode, err)
        return False, err[:200]
    return True, "Homepage embed allowlist updated"


# ── Fetch + map ───────────────────────────────────────────────────────────────


def _fetch_display(port: int) -> dict[str, Any] | None:
    try:
        resp = _http.get(f"http://127.0.0.1:{port}/api/display", params={"items": 6})
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001 - one bad app must not break the town
        return None


def _watch_app(snap: dict[str, Any], app_id: str) -> dict[str, Any]:
    watch = snap.get("watch") if isinstance(snap.get("watch"), dict) else {}
    apps = watch.get("apps") if isinstance(watch.get("apps"), list) else []
    for row in apps:
        if isinstance(row, dict) and str(row.get("id") or "") == app_id:
            return row
    return {}


def _health_level(row: dict[str, Any]) -> str:
    return str(row.get("level") or row.get("status") or "").lower()


def _base_state_from_health(row: dict[str, Any], payload: dict[str, Any] | None) -> str:
    level = _health_level(row)
    if level in {"error", "critical", "down", "unhealthy"}:
        return "error"
    if payload is None:
        return "error"
    if payload.get("ok") is False:
        return "error"
    return "idle"


def _items(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not payload:
        return []
    raw = payload.get("items")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("headline") or "").strip()
        if not title:
            continue
        out.append(
            {
                "id": str(item.get("id") or title)[:64],
                "title": title[:80],
                "sub": str(item.get("sub") or "")[:80],
                "badge": str(item.get("badge") or "")[:24],
            }
        )
    return out


def _slot_items(count: int, *, label: str = "", titles: list[str] | None = None) -> list[dict[str, Any]]:
    if titles:
        return [{"title": t[:80], "label": label} for t in titles if t]
    n = max(0, int(count))
    if n <= 0:
        return []
    return [{"count": n, "label": label}]


def _map_hub(snap: dict[str, Any]) -> dict[str, Any]:
    health = snap.get("system_health") if isinstance(snap.get("system_health"), dict) else {}
    watch = snap.get("watch") if isinstance(snap.get("watch"), dict) else {}
    level = str(health.get("level") or watch.get("level") or "").lower()
    state = "idle"
    if level in {"error", "critical"}:
        state = "error"
    elif level in {"attention", "warn", "warning", "degraded"}:
        state = "attention"
    elif not health.get("ok", True) and health:
        state = "attention"

    devices: list[dict[str, Any]] = []
    # Prefer destinations/displays from the slow collector when present.
    destinations = snap.get("destinations") if isinstance(snap.get("destinations"), dict) else {}
    for key, row in list(destinations.items())[:6]:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or key)
        ok = row.get("ok", row.get("up", True))
        devices.append(
            {
                "title": name[:40],
                "frame": piece_frame("screen-small", "on" if ok else "fault"),
                "spin": False,
            }
        )

    jobs_slot: list[dict[str, Any]] = []
    try:
        from app import jobs as jobs_mod

        running = [j for j in jobs_mod.list_jobs() if str(j.get("status") or "") == "running"]
        for job in running[:3]:
            jobs_slot.append(
                {
                    "title": str(job.get("kind") or "job")[:40],
                    "frame": piece_frame("cog", "spin"),
                    "spin": True,
                }
            )
        if running:
            state = "active" if state == "idle" else state
    except Exception:  # noqa: BLE001
        pass

    return {
        "id": "hub",
        "name": "StonePi",
        "accent": HUB_ACCENT,
        "url": "/",
        "state": state,
        "slots": {"devices": devices, "jobs": jobs_slot},
        "events": [],
        "updated": snap.get("checked_at") or _now_iso(),
        "empty_lot": False,
    }


def _map_app(app_id: str, payload: dict[str, Any] | None, snap: dict[str, Any]) -> dict[str, Any]:
    item = app_by_id(app_id) or next((a for a in APP_CATALOG if a["id"] == app_id), None) or {}
    row = _watch_app(snap, app_id)
    state = _base_state_from_health(row, payload)
    slots: dict[str, list[dict[str, Any]]] = {name: [] for name in PLOT_SLOTS.get(app_id, ())}
    items = _items(payload)
    data = payload or {}

    if app_id == "newscast":
        slots["news_wall"] = [{"title": i["title"]} for i in items[:4]]
        briefing_ready = bool(data.get("briefing") or data.get("paper") or "ago" in str(data.get("updated") or ""))
        slots["briefing"] = [
            {"frame": piece_frame("paper", "ready" if briefing_ready else "none")}
        ]
        if str(data.get("state") or "") in {"refreshing", "building"}:
            state = "active" if state == "idle" else state
    elif app_id == "eventtrakr":
        slots["poster_board"] = [{"title": i["title"]} for i in items[:6]] or [
            {"title": str(data.get("next") or "").split("·")[0].strip()}
        ]
        slots["poster_board"] = [x for x in slots["poster_board"] if x.get("title")]
        week = data.get("favourites")
        if week is None and isinstance(data.get("events"), list):
            week = len(data["events"])
        slots["calendar"] = _slot_items(int(week or 0), label="this week")
    elif app_id == "pricescout":
        titles = [i["title"] for i in items[:3]]
        if not titles and data.get("detail"):
            titles = [str(data["detail"])[:40]]
        slots["offer_board"] = [{"title": t} for t in titles]
        count = int(data.get("offers") or data.get("total") or len(items) or 0)
        slots["shelf"] = _slot_items(min(4, count))
    elif app_id == "pricewatch":
        slots["screens"] = [{"title": i["title"], "sub": i.get("sub") or ""} for i in items[:3]]
        strikes = int(data.get("strikes") or 0)
        slots["alarm"] = [
            {"frame": piece_frame("bell", "ringing" if strikes else "still")}
        ]
        if strikes:
            state = "attention" if state == "idle" else state
        if str(data.get("state") or "") in {"checking", "running"}:
            state = "active" if state == "idle" else state
    elif app_id == "pinboard":
        total = int(data.get("total") or 0)
        slots["cork_wall"] = _slot_items(min(6, total), label="cards")
        rem = data.get("reminders") if isinstance(data.get("reminders"), list) else []
        slots["reminders"] = [{"title": str(r.get("title") or "")[:40]} for r in rem[:3] if isinstance(r, dict)]
    elif app_id == "sportguide":
        on_now = str(data.get("on_now") or "")
        next_watched = str(data.get("next_watched") or "")
        lead = on_now or next_watched or (items[0]["title"] if items else "")
        slots["scoreboard"] = [{"title": lead[:60]}] if lead else []
        slots["fixtures"] = [{"title": i["title"]} for i in items[:3]]
        if on_now:
            state = "active" if state == "idle" else state
    elif app_id == "fileserve":
        used = data.get("used_pct")
        if used is None and data.get("disk_pct") is not None:
            used = data.get("disk_pct")
        fill = 0
        try:
            fill = max(0, min(4, int(float(used or 0) / 25)))
        except (TypeError, ValueError):
            fill = 0
        slots["racks"] = [{"frame": piece_frame("rack", fill)}]
        slots["dock"] = _slot_items(int(data.get("uploads") or data.get("recent") or 0), label="uploads")
        if isinstance(used, (int, float)) and float(used) >= 90:
            state = "attention" if state == "idle" else state
    elif app_id == "studio":
        busy = str(data.get("state") or "") in {"generating", "busy", "running"}
        slots["workbench"] = [
            {"frame": piece_frame("machine", "busy" if busy else "idle")}
        ]
        slots["projects"] = _slot_items(int(data.get("projects") or data.get("total") or 0), label="projects")
        if busy:
            state = "active" if state == "idle" else state
    elif app_id == "library":
        collections = data.get("collections")
        if isinstance(collections, list):
            slots["shelves"] = [{"title": str(c)[:40]} for c in collections[:6]]
        else:
            slots["shelves"] = _slot_items(int(collections or 0), label="collections")
        if str(data.get("state") or "") == "downloading":
            state = "active" if state == "idle" else state
    elif app_id == "ripple":
        queued = int(data.get("queued") or data.get("outbox") or 0)
        slots["outbox"] = _slot_items(queued, label="queued")
        faraway = data.get("faraway") if isinstance(data.get("faraway"), list) else []
        slots["faraway"] = []
        for row_f in faraway[:4]:
            if not isinstance(row_f, dict):
                continue
            city = str(row_f.get("city") or row_f.get("name") or "").strip()
            when = str(row_f.get("time") or row_f.get("part") or "").strip()
            note = str(row_f.get("note") or "").strip()
            part = str(
                row_f.get("part") or row_f.get("daypart") or row_f.get("sky") or when or "day"
            ).strip()
            title = " · ".join(p for p in (city, when) if p)
            if title:
                slots["faraway"].append(
                    {
                        "title": title[:60],
                        "note": note[:60],
                        "frame": piece_frame("window-far", part, default=2),
                    }
                )
        if data.get("delivery_failed"):
            state = "attention" if state == "idle" else state
    elif app_id == "radio":
        playing = bool(data.get("playing"))
        title = str(data.get("title") or data.get("detail") or "").strip()
        artist = str(data.get("artist") or "").strip()
        slots["on_air"] = [
            {
                "title": title[:40] or ("Playing" if playing else "Idle"),
                "sub": artist[:40],
                "frame": piece_frame("lamp", "live" if playing else "idle"),
            }
        ]
        presets = data.get("presets") if isinstance(data.get("presets"), list) else []
        slots["presets"] = [
            {"title": str(p.get("name") or p.get("title") or "")[:40]}
            for p in presets[:6]
            if isinstance(p, dict) and (p.get("name") or p.get("title"))
        ]
        if playing:
            state = "active" if state in {"idle", "success"} else state
        if data.get("output_error") or str(data.get("state") or "") == "error":
            state = "attention" if state != "error" else state

    # Soft attention from watch level when not already worse.
    if state == "idle" and _health_level(row) in {"attention", "warn", "warning", "degraded"}:
        state = "attention"

    return {
        "id": app_id,
        "name": str(item.get("name") or app_id),
        "accent": str(item.get("color") or "#4a5568"),
        "url": _public_url(item),
        "state": state,
        "slots": slots,
        "events": [],
        "updated": _now_iso(),
        "empty_lot": False,
        "_fingerprint": _fingerprint(app_id, state, slots, data),
    }


def _public_url(item: dict) -> str:
    try:
        from app.services import app_public_url

        return app_public_url(item) if item else "/"
    except Exception:  # noqa: BLE001
        path = str(item.get("path") or "/")
        return path


def _fingerprint(app_id: str, state: str, slots: dict, data: dict) -> str:
    soft = {
        "state": state,
        "slots": {k: len(v) if isinstance(v, list) else v for k, v in slots.items()},
        "detail": str(data.get("detail") or "")[:40],
        "playing": bool(data.get("playing")),
        "strikes": data.get("strikes"),
        "total": data.get("total"),
        "queued": data.get("queued") or data.get("outbox"),
    }
    return hashlib.sha256(f"{app_id}:{json.dumps(soft, sort_keys=True)}".encode()).hexdigest()[:16]


def _empty_lot(app_id: str) -> dict[str, Any]:
    item = app_by_id(app_id) or {}
    return {
        "id": app_id,
        "name": str(item.get("name") or app_id),
        "accent": str(item.get("color") or "#4a5568"),
        "url": "",
        "state": "idle",
        "slots": {name: [] for name in PLOT_SLOTS.get(app_id, ())},
        "events": [],
        "updated": _now_iso(),
        "empty_lot": True,
    }


def _apply_success_and_events(plots: dict[str, dict[str, Any]]) -> None:
    now = time.monotonic()
    with _lock:
        for plot_id, plot in plots.items():
            if plot.get("empty_lot"):
                continue
            fp = str(plot.pop("_fingerprint", "") or "")
            prev = _prev_fingerprints.get(plot_id)
            if prev and fp and prev != fp:
                events = _pending_events.setdefault(plot_id, [])
                events.append({"id": f"{plot_id}-{int(now)}", "kind": "changed", "at": _now_iso()})
                _success_until[plot_id] = now + SUCCESS_HOLD_S
            if fp:
                _prev_fingerprints[plot_id] = fp

            until = _success_until.get(plot_id, 0.0)
            if until > now and plot.get("state") == "idle":
                plot["state"] = "success"
            elif until and until <= now:
                _success_until.pop(plot_id, None)

            held = _pending_events.get(plot_id) or []
            plot["events"] = held[-3:]
            # Clear after one publish so reactions play once.
            if held:
                _pending_events[plot_id] = []


def refresh_cache(*, force: bool = False) -> dict[str, Any]:
    """Refresh the shared raw cache (all plots; viewer filter applied later)."""
    with _lock:
        age = time.monotonic() - float(_raw_cache.get("at") or 0)
        if not force and age < REFRESH_INTERVAL_S and _raw_cache.get("plots"):
            return copy.deepcopy(_raw_cache)

    from app import collector

    snap = collector.get_snapshot()
    plots: dict[str, dict[str, Any]] = {"hub": _map_hub(snap)}

    for app_id in LAUNCHER_APP_IDS:
        item = app_by_id(app_id) or {}
        port = int(item.get("port") or 0)
        payload = _fetch_display(port) if port else None
        plots[app_id] = _map_app(app_id, payload, snap)

    _apply_success_and_events(plots)

    attention = sum(1 for p in plots.values() if p.get("state") in {"attention", "error"} and not p.get("empty_lot"))
    if attention:
        summary = f"{attention} need a look" if attention != 1 else "1 needs a look"
    else:
        summary = "All healthy"

    updated = _now_iso()
    with _lock:
        _raw_cache.update({"at": time.monotonic(), "plots": plots, "summary": summary, "updated": updated})
        return copy.deepcopy(_raw_cache)


def request_refresh() -> None:
    _wake.set()


def _off_payload(*, kiosk: bool = False) -> dict[str, Any]:
    settings = load_settings()
    return {
        "ok": True,
        "enabled": False,
        "kiosk": kiosk,
        "reduced_motion": bool(settings.get("reduced_motion")),
        "summary": "Pixel World is off",
        "updated": _now_iso(),
        "plots": [],
    }


def build_state_for_carthing() -> dict[str, Any]:
    """House view for the Car Thing panel (Idle + full-page widget) over loopback."""
    settings = load_settings()
    surfaces = settings.get("surfaces") if isinstance(settings.get("surfaces"), dict) else {}
    if not settings.get("enabled") or not surfaces.get("carthing", False):
        return _off_payload(kiosk=True)
    return build_state_for_viewer(
        allowed_apps=set(LAUNCHER_APP_IDS),
        is_admin=True,
        kiosk=True,
    )


def build_state_for_viewer(
    *,
    allowed_apps: set[str] | None,
    is_admin: bool = False,
    kiosk: bool = False,
) -> dict[str, Any]:
    """Filter the cached town for one viewer (session or kiosk token owner)."""
    settings = load_settings()
    if not settings.get("enabled"):
        return _off_payload(kiosk=kiosk)

    cache = refresh_cache()
    plots_out: list[dict[str, Any]] = []
    raw_plots = cache.get("plots") or {}

    # Hub always present; detail (devices/jobs) only for admins on the signed-in page.
    hub = copy.deepcopy(raw_plots.get("hub") or _map_hub({}))
    if not is_admin:
        hub["slots"] = {"devices": [], "jobs": []}
    plots_out.append(hub)

    for app_id in LAUNCHER_APP_IDS:
        allowed = True
        if allowed_apps is not None and app_id not in allowed_apps:
            allowed = False
        if not allowed:
            plots_out.append(_empty_lot(app_id))
            continue
        plot = copy.deepcopy(raw_plots.get(app_id) or _empty_lot(app_id))
        plots_out.append(plot)

    return {
        "ok": True,
        "enabled": True,
        "kiosk": kiosk,
        "reduced_motion": bool(settings.get("reduced_motion")),
        "summary": str(cache.get("summary") or "All healthy"),
        "updated": cache.get("updated") or _now_iso(),
        "plots": plots_out,
    }


def viewer_allowed_apps(user) -> set[str] | None:
    """Apps this user may see as live plots. None means no filter (unused)."""
    if user is None:
        return set()
    if getattr(user, "is_admin", False):
        # Admins still respect household-disabled apps via catalog when available.
        return set(LAUNCHER_APP_IDS)
    return {app_id for app_id in LAUNCHER_APP_IDS if user.can_access(app_id)}


def resolve_kiosk_token(token: str) -> dict[str, Any] | None:
    """Return owner info when the token matches; else None."""
    settings = load_settings()
    if not token_ok(token, str(settings.get("token_hash") or "")):
        return None
    return {
        "user_id": str(settings.get("owner_user_id") or ""),
        "username": str(settings.get("owner_username") or ""),
    }


def kiosk_allowed_apps(owner_user_id: str) -> set[str]:
    """Re-check the token owner's grants via Auth on every refresh.

    Uses the signed ``/api/internal/people`` roster (permissions keys = granted apps).
    Falls back to apps stored on the token at mint time when Auth is unreachable.
    """
    if not owner_user_id:
        return set()
    settings = load_settings()
    fallback = {str(a) for a in (settings.get("owner_apps") or []) if str(a) in LAUNCHER_APP_IDS}
    body = None
    try:
        from stonepi_auth.internal import get_internal_json

        from app import services
        from app.config import env

        body = get_internal_json(env.auth_url, services.session_secret(), "/api/internal/people", timeout=1.5)
    except Exception:  # noqa: BLE001
        logger.info("Could not resolve kiosk owner grants; using mint-time apps")
        return fallback

    people = body.get("people") if isinstance(body, dict) else None
    if not isinstance(people, list):
        return fallback
    for row in people:
        if not isinstance(row, dict):
            continue
        if str(row.get("id") or "") != owner_user_id:
            continue
        perms = row.get("permissions") if isinstance(row.get("permissions"), dict) else {}
        allowed = {str(a) for a in perms if str(a) in LAUNCHER_APP_IDS}
        if row.get("is_admin") and not allowed:
            allowed = set(LAUNCHER_APP_IDS)
        return allowed
    return fallback


# ── Background loop ───────────────────────────────────────────────────────────


def _loop() -> None:
    while not _stop.is_set():
        try:
            refresh_cache(force=True)
        except Exception:  # noqa: BLE001
            logger.exception("Pixel World refresh failed")
        _wake.clear()
        _wake.wait(REFRESH_INTERVAL_S)


def start() -> None:
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, name="dashboard-world", daemon=True)
        _thread.start()


def stop() -> None:
    _stop.set()
    _wake.set()
