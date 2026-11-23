"""LAN vs remote and page-auth helpers for FileServe (U46 / U48)."""

from __future__ import annotations

import ipaddress
from typing import Any

from flask import Request

# Same idea as nginx's Pebble geo: private LAN only. Tailscale CGNAT (100.64/10) is off-LAN.
_LAN_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fc00::/7"),
)
_LOOPBACK = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)


def _first_ip(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if "," in value:
        value = value.split(",", 1)[0].strip()
    return value


def _is_loopback(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in _LOOPBACK)


def parse_client_ip(request: Request) -> str:
    """Client address after nginx real_ip (X-Real-IP / remote_addr).

    When the edge only shows loopback (Tailscale Serve / missing real_ip) but
    X-Forwarded-For names a client, use that left-most hop so U46 is not bypassed.
    XFF is ignored unless the apparent peer is loopback (spoofing on a direct hit).
    """
    real = _first_ip(request.headers.get("X-Real-IP") or "")
    remote = _first_ip(request.remote_addr or "")
    peer = real or remote
    xff = _first_ip(request.headers.get("X-Forwarded-For") or "")
    if peer and _is_loopback(peer) and xff and not _is_loopback(xff):
        return xff
    return peer or xff


def ip_is_lan(ip: str, *, allow_loopback: bool = True) -> bool:
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if allow_loopback and any(addr in net for net in _LOOPBACK):
        return True
    return any(addr in net for net in _LAN_NETWORKS)


def client_is_lan(request: Request) -> bool:
    return ip_is_lan(parse_client_ip(request))


def wants_basic_auth(request: Request) -> bool:
    """Non-browser / game clients keep HTTP Basic; navigations get the branded form."""
    if request.authorization is not None:
        return True
    auth = (request.headers.get("Authorization") or "").strip().lower()
    if auth.startswith("basic "):
        return True
    mode = (request.headers.get("Sec-Fetch-Mode") or "").lower()
    dest = (request.headers.get("Sec-Fetch-Dest") or "").lower()
    if mode == "navigate" or dest in ("document", "iframe"):
        return False
    if mode in ("cors", "no-cors", "same-origin") or dest in (
        "empty",
        "script",
        "style",
        "image",
        "font",
        "object",
        "embed",
    ):
        return True
    accept = (request.headers.get("Accept") or "").lower()
    if accept and "text/html" not in accept and "*/*" not in accept:
        return True
    return False


def page_auth_session_key(page_id: int) -> str:
    return f"page_auth:{int(page_id)}"


def mark_page_authorized(session: Any, page_id: int) -> None:
    session[page_auth_session_key(page_id)] = True
    session.modified = True


def page_authorized_in_session(session: Any, page_id: int) -> bool:
    return bool(session.get(page_auth_session_key(page_id)))
