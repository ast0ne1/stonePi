"""Personal alerts API — the caller's own subscription only.

Used by the Dashboard Notifications page (server-side, forwarding the
person's cookies). Authenticated by the shared StonePi session; writes need
the CSRF header. Nothing here reads or changes another person's record.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from stonepi_auth.csrf import csrf_ok_request
from stonepi_auth.session import COOKIE_NAME, PlatformUser, decode_session

from app.people import load_people, session_secret

router = APIRouter(prefix="/api/me")

AUDIENCE_LABELS = {"personal": "Just for you", "household": "Household", "admin": "Admins"}


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"ok": False, "message": message}, status_code=status)


def _caller(request: Request) -> tuple[PlatformUser | None, bool, JSONResponse | None]:
    """``(user, phone_alerts_allowed, error)``."""
    secret = session_secret()
    user = decode_session(request.cookies.get(COOKIE_NAME), secret) if secret else None
    if user is None:
        return None, False, _error(401, "Not signed in")
    people = load_people()
    if people is not None:
        person = people.get(user.user_id)
        if person is None:  # disabled or deleted since the cookie was issued
            return None, False, _error(401, "Not signed in")
        return user, bool(person.get("phone_alerts")), None
    # Auth unreachable: fall back to what the signed session says.
    from stonepi_auth.alerts import phone_alerts_allowed

    return user, phone_alerts_allowed(user), None


def _csrf_ok(request: Request) -> bool:
    header = request.headers.get("x-stonepi-csrf") or ""
    return csrf_ok_request(request, header_token=header)


def _offered(user: PlatformUser, prefs: dict[str, Any]) -> list[dict[str, Any]]:
    """Events this person may tick: approved, and admin-only ones for admins."""
    import stonepi_notify
    from stonepi_contracts import AUDIENCE_ADMIN, EVENT_CATALOG

    out = []
    for ev in EVENT_CATALOG:
        approval = stonepi_notify.event_approval(ev.id, prefs)
        if not approval["approved"]:
            continue
        audience = stonepi_notify.effective_audience({"id": ev.id, "audience": ev.audience}, approval)
        if (audience == AUDIENCE_ADMIN or approval["admin_only"]) and not user.is_admin:
            continue
        out.append({"event": ev, "audience": audience})
    return out


def _subscribe_links(server: str, topic: str) -> dict[str, str]:
    web = f"{server.rstrip('/')}/{quote(topic, safe='')}"
    parts = urlsplit(server)
    host = parts.netloc or "ntfy.sh"
    # The ntfy app assumes https; a plain-http server needs saying so.
    insecure = "?secure=false" if parts.scheme == "http" else ""
    return {"web_url": web, "app_url": f"ntfy://{host}/{quote(topic, safe='')}{insecure}"}


def _topics(user: PlatformUser, server: str, sub: dict[str, Any] | None) -> dict[str, Any]:
    """How this person's topic is chosen: generated (ntfy.sh) or named by them (own server)."""
    import stonepi_notify

    named = stonepi_notify.is_own_server(server)
    current = (sub or {}).get("topic") or ""
    ready = stonepi_notify.topic_ready(sub, server)
    if named and ready and current.startswith(stonepi_notify.TOPIC_PREFIX):
        suggested = current
    else:
        suggested = stonepi_notify.suggest_topic(user.username, user_id=user.user_id)
    prefix = stonepi_notify.TOPIC_PREFIX
    return {
        "named": named,
        "prefix": prefix,
        "suggested": suggested,
        "suggested_suffix": suggested[len(prefix) :],
        "max_suffix": stonepi_notify.TOPIC_MAX_LEN - len(prefix),
        "server": server,
        "host": urlsplit(server).netloc or server,
        # Had a topic, but on another server (the admin moved it): pick one again.
        "moved": bool(current) and not ready,
    }


def _payload(user: PlatformUser, allowed: bool) -> dict[str, Any]:
    import stonepi_notify
    from stonepi_contracts import app_label

    ntfy = stonepi_notify.load_destinations().get("ntfy") or {}
    available = bool(ntfy.get("enabled"))
    body: dict[str, Any] = {
        "ok": True,
        "available": available,
        "allowed": allowed,
        "is_admin": user.is_admin,
        "subscription": None,
        "subscribe": None,
        "groups": [],
        "needs_setup": allowed and available,
        "topics": None,
    }
    if not allowed:
        return body
    server = str(ntfy.get("server") or stonepi_notify.DEFAULT_NTFY_SERVER)
    sub = stonepi_notify.get_subscription(user.user_id)
    ready = stonepi_notify.topic_ready(sub, server)
    body["topics"] = _topics(user, server, sub)
    ticks = (sub or {}).get("events") or {}
    groups: dict[str, dict[str, Any]] = {}
    for item in _offered(user, stonepi_notify.load_prefs()):
        ev = item["event"]
        group = groups.setdefault(ev.app, {"id": ev.app, "label": app_label(ev.app), "events": []})
        group["events"].append(
            {
                "id": ev.id,
                "label": ev.label,
                "blurb": ev.blurb,
                "audience": item["audience"],
                "audience_label": AUDIENCE_LABELS.get(item["audience"], item["audience"]),
                "ticked": bool(ticks.get(ev.id)),
            }
        )
    body["groups"] = list(groups.values())
    if sub:
        body["subscription"] = {
            "enabled": sub["enabled"],
            "topic": sub["topic"],
            "ready": ready,
            "quiet_hours": sub["quiet_hours"],
            "updated_at": sub["updated_at"],
        }
        if ready:
            body["subscribe"] = _subscribe_links(server, sub["topic"])
    # Never set up = no personal topic yet (on this server). Someone who turned alerts
    # off keeps their topic, so they don't get the "not set up" nudge again.
    body["needs_setup"] = available and not ready
    return body


def _named_topic(user: PlatformUser, raw: Any) -> tuple[str | None, JSONResponse | None]:
    """Check a topic the person typed: valid, not someone else's, and ntfy takes a message on it."""
    import stonepi_notify

    topic, problem = stonepi_notify.clean_topic(str(raw or ""))
    if topic is None:
        return None, _error(400, problem)
    owner = stonepi_notify.topic_owner(topic)
    if owner is not None and owner != user.user_id:
        return None, _error(409, f"{topic} is already someone else's topic. Pick another name.")
    result = stonepi_notify.deliver_ntfy(
        title="StonePi",
        body=f"Your StonePi alerts will arrive on {topic}.",
        tags="white_check_mark",
        source="notify",
        event_id="notify.topic_check",
        topic=topic,
        user=user.user_id,
    )
    if not result.get("ok"):
        cfg = stonepi_notify.load_destinations().get("ntfy") or {}
        return None, _error(502, f"Topic not saved: {stonepi_notify.explain_failure(result, cfg=cfg)}")
    return topic, None


@router.get("/subscription")
def get_subscription(request: Request):
    user, allowed, err = _caller(request)
    if err is not None:
        return err
    return _payload(user, allowed)


@router.put("/subscription")
async def put_subscription(request: Request):
    import stonepi_notify

    user, allowed, err = _caller(request)
    if err is not None:
        return err
    if not allowed:
        return _error(403, "Phone alerts are not allowed for your account.")
    if not _csrf_ok(request):
        return _error(403, "CSRF check failed")
    try:
        body = await request.json()
    except Exception:
        return _error(400, "invalid json")
    if not isinstance(body, dict):
        return _error(400, "Expected a JSON object")

    snapshot = {"username": user.username, "is_admin": user.is_admin}
    ntfy = stonepi_notify.load_destinations().get("ntfy") or {}
    server = str(ntfy.get("server") or stonepi_notify.DEFAULT_NTFY_SERVER)
    named = stonepi_notify.is_own_server(server)
    current = stonepi_notify.get_subscription(user.user_id)
    if body.get("enabled") is True and not ntfy.get("enabled"):
        return _error(409, "Phone alerts are not turned on for the household yet.")
    topic: str | None = None
    if "topic" in body:
        if not named:
            return _error(409, "On ntfy.sh StonePi makes your topic; use New topic to change it.")
        topic, problem = _named_topic(user, body.get("topic"))
        if problem is not None:
            return problem
    if body.get("enabled") is True:
        if named and topic is None and not stonepi_notify.topic_ready(current, server):
            return _error(400, "Pick a topic for your phone first.")
        if not named and current and not stonepi_notify.topic_ready(current, server):
            # Back on ntfy.sh after an own server: a fresh random topic.
            stonepi_notify.rotate_topic(user.user_id, username=user.username, server=server)
        stonepi_notify.enable_subscription(user.user_id, **snapshot, topic=topic, server=server)
    elif topic is not None:
        if not (current and current.get("enabled")):
            return _error(409, "Turn on personal alerts first.")
        stonepi_notify.save_subscription(user.user_id, {"topic": topic, "server": server})
    updates: dict[str, Any] = dict(snapshot)
    if body.get("enabled") is False:
        updates["enabled"] = False
    if isinstance(body.get("events"), dict):
        offered = {item["event"].id for item in _offered(user, stonepi_notify.load_prefs())}
        current = (stonepi_notify.get_subscription(user.user_id) or {}).get("events") or {}
        # Keep ticks for events not offered right now (e.g. temporarily unapproved).
        events = {k: v for k, v in current.items() if k not in offered}
        events.update({k: bool(v) for k, v in body["events"].items() if k in offered})
        updates["events"] = events
    if isinstance(body.get("quiet_hours"), dict):
        quiet = body["quiet_hours"]
        updates["quiet_hours"] = {k: quiet[k] for k in ("enabled", "start", "end") if k in quiet}
    stonepi_notify.save_subscription(user.user_id, updates)
    return _payload(user, allowed)


def _app_payload(user: PlatformUser, allowed: bool, app_id: str) -> dict[str, Any]:
    """One app's slice for its header bell panel: your alerts there, the last one, new or not."""
    import stonepi_notify
    from stonepi_contracts import app_label

    ntfy = stonepi_notify.load_destinations().get("ntfy") or {}
    available = bool(ntfy.get("enabled"))
    body: dict[str, Any] = {
        "ok": True,
        "app": app_id,
        "label": "StonePi" if app_id == "dashboard" else app_label(app_id),
        "available": available,
        "allowed": allowed,
        "enabled": False,
        "needs_setup": False,
        "events": [],
        "last": None,
        "recent": [],
        "seen_at": None,
        "unseen": False,
    }
    if not allowed:
        return body
    sub = stonepi_notify.get_subscription(user.user_id)
    ticks = (sub or {}).get("events") or {}
    ready = stonepi_notify.topic_ready(sub, str(ntfy.get("server") or ""))
    body["enabled"] = bool(sub and sub["enabled"] and ready)
    body["needs_setup"] = available and not ready
    # "dashboard" is every app: the Dashboard's bell panel.
    body["events"] = [
        {
            "id": item["event"].id,
            "label": item["event"].label,
            "app": item["event"].app,
            "app_label": app_label(item["event"].app),
            "ticked": bool(ticks.get(item["event"].id)),
        }
        for item in _offered(user, stonepi_notify.load_prefs())
        if app_id == "dashboard" or item["event"].app == app_id
    ]
    recent = [{**r, "app_label": app_label(r["app"])} for r in stonepi_notify.recent_alerts(user.user_id, app_id)]
    last = recent[0] if recent else None
    seen = stonepi_notify.seen_at(user.user_id, app_id)
    body.update(last=last, recent=recent, seen_at=seen, unseen=stonepi_notify.unseen(last, seen))
    return body


def _known_app(app_id: str) -> bool:
    from stonepi_contracts import APP_LABELS

    return app_id in APP_LABELS or app_id == "dashboard"


@router.get("/apps/{app_id}")
def get_app(request: Request, app_id: str):
    user, allowed, err = _caller(request)
    if err is not None:
        return err
    if not _known_app(app_id):
        return _error(404, "Unknown app")
    return _app_payload(user, allowed, app_id)


@router.post("/apps/{app_id}/seen")
async def post_app_seen(request: Request, app_id: str):
    """The person opened this app's bell panel: clear its dot.

    Sent by the panel as a plain form post (it may come from another port in
    local dev), so the CSRF token can also arrive as a ``csrf_token`` field.
    """
    import stonepi_notify

    user, _allowed, err = _caller(request)
    if err is not None:
        return err
    if not _known_app(app_id):
        return _error(404, "Unknown app")
    form_token = ""
    if "form" in (request.headers.get("content-type") or ""):
        form_token = str((await request.form()).get("csrf_token") or "")
    header = request.headers.get("x-stonepi-csrf") or ""
    if not csrf_ok_request(request, form_token=form_token, header_token=header):
        return _error(403, "CSRF check failed")
    return {"ok": True, "seen_at": stonepi_notify.mark_seen(user.user_id, app_id)}


@router.post("/apps/{app_id}/clear")
async def post_app_clear(request: Request, app_id: str):
    """Clear this app's bell panel for the caller (``dashboard`` = every app).

    Hides what the panel lists, up to now, for this person only: nothing is deleted
    and Notify's history is untouched. Same form-post / CSRF rules as ``/seen``.
    """
    import stonepi_notify

    user, _allowed, err = _caller(request)
    if err is not None:
        return err
    if not _known_app(app_id):
        return _error(404, "Unknown app")
    form_token = ""
    if "form" in (request.headers.get("content-type") or ""):
        form_token = str((await request.form()).get("csrf_token") or "")
    header = request.headers.get("x-stonepi-csrf") or ""
    if not csrf_ok_request(request, form_token=form_token, header_token=header):
        return _error(403, "CSRF check failed")
    return {"ok": True, "cleared_at": stonepi_notify.mark_cleared(user.user_id, app_id)}


@router.post("/test")
def post_test(request: Request):
    import stonepi_notify

    user, allowed, err = _caller(request)
    if err is not None:
        return err
    if not allowed:
        return _error(403, "Phone alerts are not allowed for your account.")
    if not _csrf_ok(request):
        return _error(403, "CSRF check failed")
    sub = stonepi_notify.get_subscription(user.user_id)
    cfg = stonepi_notify.load_destinations().get("ntfy") or {}
    if not (sub and sub["enabled"] and stonepi_notify.topic_ready(sub, str(cfg.get("server") or ""))):
        return _error(409, "Turn on personal alerts first.")
    result = stonepi_notify.deliver_ntfy(
        title="StonePi",
        body="Personal alerts are working on this phone.",
        tags="white_check_mark",
        source="notify",
        event_id="notify.test_personal",
        topic=sub["topic"],
        user=user.user_id,
    )
    if not result.get("ok"):
        return _error(502, stonepi_notify.explain_failure(result, cfg=cfg)[:200])
    return {"ok": True, "message": "Test sent."}


@router.post("/rotate")
def post_rotate(request: Request):
    import stonepi_notify

    user, allowed, err = _caller(request)
    if err is not None:
        return err
    if not allowed:
        return _error(403, "Phone alerts are not allowed for your account.")
    if not _csrf_ok(request):
        return _error(403, "CSRF check failed")
    if not stonepi_notify.get_subscription(user.user_id):
        return _error(409, "Turn on personal alerts first.")
    server = str((stonepi_notify.load_destinations().get("ntfy") or {}).get("server") or stonepi_notify.DEFAULT_NTFY_SERVER)
    if stonepi_notify.is_own_server(server):
        return _error(409, "On your own ntfy server you name your topic; change it instead.")
    stonepi_notify.rotate_topic(user.user_id, username=user.username, server=server)
    return _payload(user, allowed)
