from __future__ import annotations

import base64
import logging
from typing import Any
from urllib.parse import quote

import httpx

from .destinations import DEFAULT_NTFY_SERVER, load_destinations, vault_ntfy_password, vault_ntfy_token
from .history import append_history

logger = logging.getLogger("stonepi.notify.ntfy")

# Where the connection check publishes: inside the stonepi- prefix, so the one access
# rule StonePi's account needs (write to stonepi-*) also covers it. Nobody subscribes.
CHECK_TOPIC = "stonepi-check"


def auth_header(
    cfg: dict[str, Any],
    *,
    token: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> str | None:
    """The ``Authorization`` value for this config, or None to send without one.

    ``token``/``username``/``password`` override the saved values (used to check a
    sign-in before it is saved); None means "use what's saved".
    """
    signin_server = str(cfg.get("signin_server") or "")
    if signin_server and signin_server != str(cfg.get("server") or DEFAULT_NTFY_SERVER).strip().rstrip("/"):
        return None  # that password or token is another server's: don't hand it to this one
    if cfg.get("auth") == "password":
        user = str(cfg.get("username") or "") if username is None else str(username)
        secret = vault_ntfy_password() if password is None else str(password)
        if user and secret:
            raw = f"{user}:{secret}".encode("utf-8")
            return "Basic " + base64.b64encode(raw).decode("ascii")
        return None
    value = (vault_ntfy_token() if token is None else str(token)).strip()
    return f"Bearer {value}" if value else None


def explain_failure(result: dict[str, Any], *, cfg: dict[str, Any] | None = None) -> str:
    """A plain sentence for a failed publish (401/403/unreachable), else ntfy's own reply."""
    status = result.get("status")
    signin = "username and password" if (cfg or {}).get("auth") == "password" else "access token"
    if status == 401:
        return f"The ntfy server refused StonePi's sign-in. Check the {signin}."
    if status == 403:
        # ntfy also answers 403 when no sign-in arrived (anonymous on a deny-all server), so don't claim one did.
        return (
            "The ntfy server won't let StonePi send to this topic. Check that StonePi's account has "
            f"write access to stonepi-* and that its {signin} reaches the server (a proxy can drop it)."
        )
    if status is None:
        return f"Couldn't reach the ntfy server: {str(result.get('message') or '')[:160]}"
    return str(result.get("message") or f"HTTP {status}")[:240]


def _post(server: str, topic: str, body: str, headers: dict[str, str]) -> dict[str, Any]:
    url = f"{server}/{quote(topic, safe='')}"
    try:
        with httpx.Client(timeout=httpx.Timeout(8.0, connect=3.0), follow_redirects=True) as client:
            response = client.post(url, content=body.encode("utf-8"), headers=headers)
            if response.request.method != "POST":
                # A 301/302 turns the POST into a GET of a web page: a 200, but nothing was sent.
                real = str(response.url.copy_with(path="/", query=None)).rstrip("/")
                return {"ok": False, "status": 301, "message": f"That address redirects to {real}, so nothing was sent. Use {real} as the server address."}
            ok = response.status_code < 400
            message = "Sent." if ok else (response.text or f"HTTP {response.status_code}")[:240]
            return {"ok": ok, "message": message, "status": response.status_code}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ntfy deliver failed: %s", exc)
        return {"ok": False, "message": str(exc)[:240], "status": None}


def check_ntfy(
    server: str,
    *,
    auth: str = "token",
    token: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    """Can StonePi send to ``server`` with this sign-in? Sends one silent, uncached message.

    ``{"ok", "message", "status"}``; ``message`` is a plain sentence when it failed.
    """
    server = str(server or "").strip().rstrip("/")
    if not server.startswith(("https://", "http://")):
        return {"ok": False, "message": "Enter the server address with https:// or http://.", "status": None}
    cfg = {"auth": auth}
    headers = {"Title": "StonePi connection check", "Priority": "1", "Cache": "no", "Firebase": "no"}
    value = auth_header(cfg, token=token, username=username, password=password)
    if value:
        headers["Authorization"] = value
    result = _post(server, CHECK_TOPIC, "StonePi checked that it can send alerts here.", headers)
    if not result["ok"]:
        result["message"] = explain_failure(result, cfg=cfg)
    return result


def publish_ntfy(
    *,
    topic: str,
    title: str,
    body: str,
    priority: int | None = None,
    tags: str = "",
    click_url: str | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """POST one message to one topic on the configured server. No history."""
    cfg = cfg if cfg is not None else (load_destinations().get("ntfy") or {})
    if not cfg.get("enabled"):
        return {"ok": False, "message": "ntfy disabled", "skipped": True}
    topic = str(topic or "").strip()
    if not topic:
        return {"ok": False, "message": "ntfy topic not set", "skipped": True}
    server = str(cfg.get("server") or DEFAULT_NTFY_SERVER).strip().rstrip("/") or DEFAULT_NTFY_SERVER
    try:
        prio = int(priority if priority is not None else cfg.get("default_priority") or 3)
    except (TypeError, ValueError):
        prio = 3
    headers: dict[str, str] = {
        "Title": (title or "StonePi")[:200],
        "Priority": str(max(1, min(5, prio))),
    }
    if tags:
        headers["Tags"] = tags[:120]
    authorization = auth_header(cfg)
    if authorization:
        headers["Authorization"] = authorization
    if click_url:
        headers["Click"] = click_url
    return _post(server, topic, body or title or "", headers)


def deliver_ntfy(
    *,
    title: str,
    body: str,
    priority: int | None = None,
    tags: str = "",
    click_url: str | None = None,
    source: str = "",
    event_id: str = "",
    topic: str | None = None,
    user: str = "",
) -> dict[str, Any]:
    """Send one message and record it in history.

    ``topic`` defaults to the household channel. ``user``: the person whose own topic
    this is (a personal test), recorded as their delivery so their bell lists it.
    """
    cfg = load_destinations().get("ntfy") or {}
    target = topic if topic is not None else cfg.get("household_topic")
    result = publish_ntfy(
        topic=str(target or ""),
        title=title,
        body=body,
        priority=priority,
        tags=tags,
        click_url=click_url,
        cfg=cfg,
    )
    if result.get("skipped"):
        return result
    deliveries = None
    if user:
        from .subscriptions import redact_topic

        deliveries = [
            {
                "kind": "personal",
                "user": str(user),
                "topic": redact_topic(str(target or "")),
                "ok": bool(result.get("ok")),
                "silent": False,
                "message": str(result.get("message") or "")[:120],
            }
        ]
    append_history(
        channel="ntfy",
        ok=bool(result.get("ok")),
        title=title,
        message=result.get("message") or "",
        source=source,
        event_id=event_id,
        deliveries=deliveries,
    )
    return result


def send_test_notification(topic: str | None = None) -> dict[str, Any]:
    return deliver_ntfy(
        title="StonePi Notify",
        body="Test notification from StonePi.",
        tags="white_check_mark",
        source="notify",
        event_id="notify.test",
        topic=topic,
    )
