"""Dashboard Notifications page — each person's own personal alerts.

Opened from the top-bar bell. Reads and writes the person's subscription
through Notify's ``/api/me/*`` API, forwarding their session; Notify only
ever touches the caller's own record.
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from stonepi_auth.alerts import NOTIFICATIONS_PATH

from app import services
from app.routes import _html, _require_csrf, _user_or_login

router = APIRouter()

ON = {"1", "on", "true"}


def _qr_svg(url: str) -> str:
    try:
        import segno
    except ImportError:  # optional: page still works with the link alone
        return ""
    return segno.make(url, error="m").svg_inline(scale=5, border=2, dark="#000", light="#fff")


def _back(msg: str = "", err: str = "") -> RedirectResponse:
    query = ""
    if err:
        query = f"?err={quote(err, safe='')}"
    elif msg:
        query = f"?msg={quote(msg, safe='')}"
    return RedirectResponse(f"{NOTIFICATIONS_PATH}{query}", status_code=303)


@router.get("/notifications")
def notifications_old_path(request: Request):
    # Old address (links, bookmarks). 302 so no browser caches it the way the old 308 was.
    query = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(f"{NOTIFICATIONS_PATH}{query}", status_code=302)


@router.get(NOTIFICATIONS_PATH, response_class=HTMLResponse)
def notifications_page(request: Request):
    user, redirected = _user_or_login(request, require_dashboard=False)
    if redirected:
        return redirected
    status, state = services.notify_request("GET", "/api/me/subscription", dict(request.cookies))
    unreachable = status != 200
    if unreachable:
        state = {"allowed": False, "available": False, "groups": []}
    sub = state.get("subscription") or {}
    subscribe = state.get("subscribe") or {}
    # "ready": the topic is on the household's current ntfy server (missing = older Notify = yes).
    enabled = bool(sub.get("enabled") and sub.get("topic") and sub.get("ready", True))
    return _html(
        request,
        "notifications.html",
        user,
        {
            "active": "notifications",
            "error": request.query_params.get("err") or (state.get("message") if unreachable else None),
            "message": request.query_params.get("msg") or None,
            "alerts": state,
            "alerts_unreachable": unreachable,
            "alerts_enabled": enabled,
            "subscription": sub,
            "subscribe": subscribe,
            "qr_svg": _qr_svg(subscribe["web_url"]) if enabled and subscribe.get("web_url") else "",
            "offered_ids": [e["id"] for g in state.get("groups") or [] for e in g.get("events") or []],
            "pi_clock": datetime.now().astimezone().strftime("%H:%M"),
            "notify_destinations_url": services.notify_page_url("alerts"),
            "notify_approvals_url": services.notify_page_url("alerts#choose"),
            "alerts_bell_state": _bell(request, user, None if unreachable else state),
        },
    )


def _bell(request: Request, user, fresh: dict | None) -> dict:
    """Shared header state; this page's own fresh answer decides whether the bell shows."""
    from app import routes

    bell = routes._alerts_bell(request, user)
    if fresh is not None:
        bell["show"] = bool(fresh.get("allowed") and fresh.get("available"))
    return bell


@router.post(NOTIFICATIONS_PATH)
@router.post("/notifications")  # forms on pages loaded before the move
async def notifications_action(request: Request):
    from stonepi_contracts import forget_alerts_status

    user, redirected = _user_or_login(request, require_dashboard=False)
    if redirected:
        return redirected
    form = await request.form()
    if not _require_csrf(request, form):
        return _back(err="Form expired. Try again.")
    action = str(form.get("action") or "").strip()
    cookies = dict(request.cookies)

    if action == "on":
        payload: dict = {"enabled": True}
        if "topic" in form:  # own ntfy server: the person names their topic
            payload["topic"] = str(form.get("topic") or "").strip()
        status, body = services.notify_request("PUT", "/api/me/subscription", cookies, payload)
        if "topic" in payload:
            done = "Personal alerts are on. Subscribe to your topic in the ntfy app."
        else:
            done = "Personal alerts are on. Scan the code with your phone."
    elif action == "topic":
        topic = str(form.get("topic") or "").strip()
        status, body = services.notify_request("PUT", "/api/me/subscription", cookies, {"topic": topic})
        done = "Topic changed. Subscribe to the new topic in the ntfy app."
    elif action == "off":
        status, body = services.notify_request("PUT", "/api/me/subscription", cookies, {"enabled": False})
        done = "Personal alerts are off."
    elif action == "test":
        status, body = services.notify_request("POST", "/api/me/test", cookies)
        done = "Test sent. Check your phone."
    elif action == "rotate":
        status, body = services.notify_request("POST", "/api/me/rotate", cookies)
        done = "New topic created. Subscribe again on your phone with the new code."
    elif action == "save_events":
        offered = [x for x in str(form.get("offered") or "").split(",") if x]
        events = {eid: str(form.get(f"event_{eid}") or "") in ON for eid in offered}
        status, body = services.notify_request("PUT", "/api/me/subscription", cookies, {"events": events})
        done = "Alert choices saved."
    elif action == "save_quiet":
        quiet = {
            "enabled": str(form.get("quiet_enabled") or "") in ON,
            "start": str(form.get("quiet_start") or "").strip(),
            "end": str(form.get("quiet_end") or "").strip(),
        }
        status, body = services.notify_request("PUT", "/api/me/subscription", cookies, {"quiet_hours": quiet})
        done = "Quiet hours saved."
    else:
        return _back(err="Unknown action.")

    forget_alerts_status(user.user_id)
    if status >= 400:
        return _back(err=str(body.get("message") or "Something went wrong.")[:200])
    return _back(msg=done)
