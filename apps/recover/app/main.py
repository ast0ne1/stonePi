"""StonePi Recover UI — HTML login (portal chrome) + restore picker."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, quote_plus

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import BRAND_ROOT, __asset_rev__, __fonts_rev__, __version__

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8099"))
PASSWD_FILE = Path(os.environ.get("STONEPI_RECOVER_PASSWD", "/etc/stonepi/recover.passwd"))
# Pre-rename (Recovery) names — read as a fallback and migrated forward on startup.
LEGACY_PASSWD_FILE = Path("/etc/stonepi/recovery.passwd")
LEGACY_VAULT_KEY = "STONEPI_RECOVERY_PASSWORD"
HELPER = "/usr/local/sbin/stonepi-backup-helper"
RESTORE_REASON_FILE = Path("/run/stonepi-restore.reason")
SESSION_COOKIE = "stonepi_recover"
SESSION_MAX_AGE = 60 * 60 * 12  # 12 hours
CSRF_COOKIE = "stonepi_recover_csrf"
# Shared secret nginx adds as X-StonePi-Proxy on /recover/ (install.sh writes both, root 0600).
# Proxy headers are trusted only alongside it, so other local processes can't forge X-Real-IP.
PROXY_TOKEN_FILE = Path(os.environ.get("STONEPI_RECOVER_PROXY_TOKEN", "/etc/stonepi/recover-proxy.token"))
PROXY_TOKEN_HEADER = "x-stonepi-proxy"
# Platform SSO cookies (stonepi_auth.session.COOKIE_NAME / CSRF_COOKIE), named here so
# Recover can sign a browser out even when the shared packages fail to import.
PLATFORM_COOKIES = ("stonepi", "stonepi_csrf")
# Fixed login-page notices (?msg=<code>) so the query string can't inject arbitrary text.
LOGIN_NOTICES = {"signed-out": "Signed out."}
AUTH_ADDR = ("127.0.0.1", 8011)  # nginx upstream stonepi_auth
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES_PER_IP = 5
# Ceiling across every client so a spoofed or rotating source can't brute-force the password.
LOGIN_MAX_FAILURES_GLOBAL = 30
_login_failures: dict[str, list[float]] = defaultdict(list)
VAULT_PASSWORD_KEYS = ("STONEPI_RECOVER_PASSWORD", LEGACY_VAULT_KEY)
LOCAL_BACKUP_DIR = Path("/var/backups/stonepi/current")
USB_BACKUP_ROOT = Path("/mnt/stonepi-backup/RaspberryPi-Backup")
# Services on the home page, grouped, with friendly names. Kept here rather than read from
# stonepi_auth's catalog so the list still renders when the shared packages are broken.
SERVICE_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "Core",
        (
            ("nginx", "Web server"),
            ("stonepi-auth", "Auth"),
            ("stonepi-dashboard", "Dashboard"),
            ("stonepi-notify", "Notify"),
            ("stonepi-agentlink", "AgentLink"),
        ),
    ),
    (
        "Apps",
        (
            ("stonepi-newscast", "NewsCast"),
            ("stonepi-fileserve", "FileServe"),
            ("stonepi-eventtrakr", "EventTrakr"),
            ("stonepi-pinboard", "Pinboard"),
            ("stonepi-studio", "Studio"),
            ("stonepi-pricescout", "PriceScout"),
            ("stonepi-sportguide", "SportGuide"),
            ("stonepi-pricewatch", "PriceWatch"),
            ("stonepi-library", "Library"),
            ("stonepi-ripple", "Ripple"),
            ("stonepi-radio", "Radio"),
        ),
    ),
    (
        "Background",
        (
            ("stonepi-kiwix", "Offline library (Kiwix)"),
            ("stonepi-failover-monitor", "Failover monitor"),
            ("stonepi-carthing", "Car Thing panel"),
        ),
    ),
)
UNITS = [unit for _group, rows in SERVICE_GROUPS for unit, _name in rows]
# Units shown on Logs when nothing has failed (the original combined journal).
DEFAULT_LOG_UNITS = ("stonepi-dashboard", "stonepi-auth", "stonepi-notify", "nginx")
FAILOVER_FLAG = Path("/var/lib/stonepi/failover")
# Written by stonepi-backup while it has the apps stopped (same rules in stonepi-failover-monitor).
BACKUP_MARK = Path("/run/stonepi-backup.running")
BACKUP_MAX_SECONDS = 30 * 60
PROC_DIR = Path("/proc")
BACKUP_PAUSE_FILE = Path("/var/lib/stonepi/last-backup-pause.txt")
BACKUP_STARTED_COOKIE = "stonepi_backup_started"
BACKUP_PAUSE_DEFAULT = 120  # seconds, until a backup has been timed
BACKUP_STEPS = {
    "stopping": "Pausing the apps",
    "databases": "Copying databases",
    "data": "Copying app data",
    "settings": "Copying settings",
    "starting": "Starting the apps again",
}
BACKUP_BUSY_URL = "./?err=A+backup+is+running.+Try+again+when+it%27s+done."
RESTORE_PREVIEW = 3  # newest backups shown before "Show all"

APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))


def _use_header_templates() -> bool:
    """Shared ``stonepi/header.html`` when stonepi_auth imports, else Recover's own fallback.

    Recover must render when the shared packages are broken, so the fallback (a plain
    Log out) sits last in the loader chain and the shared copy wins whenever it loads.
    """
    from jinja2 import ChoiceLoader, FileSystemLoader

    try:
        from stonepi_auth.alerts import add_shared_templates

        add_shared_templates(templates.env)
        shared = True
    except Exception:  # noqa: BLE001
        shared = False
    loader = templates.env.loader
    fallback = FileSystemLoader(str(APP_DIR / "templates_fallback"))
    if isinstance(loader, ChoiceLoader):
        loader.loaders = [*loader.loaders, fallback]
    else:
        templates.env.loader = ChoiceLoader([loader, fallback])
    return shared


SHARED_HEADER = _use_header_templates()

log = logging.getLogger("stonepi.recover")

app = FastAPI(title="StonePi Recover", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")
# Fonts, tokens and icons for direct :8099 use (nginx serves /assets/ itself otherwise).
if BRAND_ROOT is not None:
    for _url, _sub in (("/assets/fonts", "fonts"), ("/assets/brand", "static")):
        if (BRAND_ROOT / _sub).is_dir():
            app.mount(_url, StaticFiles(directory=str(BRAND_ROOT / _sub)), name=f"brand_{_sub}")


def _dev_mode() -> bool:
    """Windows run-dev or an explicit opt-in; never true on a normal Pi install."""
    return os.name == "nt" or (os.environ.get("RECOVER_DEV") or "").strip() == "1"


def _csrf_token(request: Request) -> str:
    current = (request.cookies.get(CSRF_COOKIE) or "").strip()
    return current or secrets.token_urlsafe(32)


def _set_csrf_cookie(response, token: str) -> None:
    response.set_cookie(CSRF_COOKIE, token, max_age=SESSION_MAX_AGE, httponly=True, samesite="strict", path="/")


def _csrf_valid(request: Request, form_token: str | None) -> bool:
    """Double-submit check: the hidden form field must match Recover's own CSRF cookie."""
    cookie = (request.cookies.get(CSRF_COOKIE) or "").strip()
    supplied = (form_token or "").strip()
    if not cookie or not supplied:
        return False
    return hmac.compare_digest(cookie.encode(), supplied.encode())


def _csrf_reject() -> RedirectResponse:
    return RedirectResponse("./?err=That+form+expired.+Refresh+and+try+again.", status_code=303)


_LOOPBACK = {"127.0.0.1", "::1"}
# (path, mtime_ns, token); re-read when the file changes. The missing-file warning logs once.
_proxy_token_cache: tuple[str, int, str] | None = None
_proxy_token_warned = False


def _proxy_token() -> str:
    """nginx's shared secret from PROXY_TOKEN_FILE, or "" when missing/unreadable."""
    global _proxy_token_cache, _proxy_token_warned
    path = PROXY_TOKEN_FILE
    try:
        mtime = path.stat().st_mtime_ns
        cached = _proxy_token_cache
        if cached and cached[0] == str(path) and cached[1] == mtime:
            return cached[2]
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        token, mtime = "", -1
    _proxy_token_cache = (str(path), mtime, token)
    if not token and not _proxy_token_warned:
        _proxy_token_warned = True
        log.warning(
            "Recover proxy token %s missing or unreadable: treating every request as direct "
            "(nginx traffic shares the loopback login bucket). Re-run deploy/install.sh.",
            path,
        )
    return token


def _behind_proxy(request: Request) -> bool:
    """True when nginx proxied this request (served under /recover/), False on direct :8099.

    nginx connects from loopback and adds X-StonePi-Proxy with the root-only token from
    PROXY_TOKEN_FILE. Any other local process (or a :8099 client) lacks it, so its
    X-Real-IP / X-Forwarded-Host are ignored. No token file means nothing counts as proxied.
    """
    peer = request.client.host if request.client else ""
    if peer not in _LOOPBACK:
        return False
    supplied = (request.headers.get(PROXY_TOKEN_HEADER) or "").strip()
    if not supplied:
        return False
    expected = _proxy_token()
    if not expected:
        return False
    return hmac.compare_digest(supplied.encode(), expected.encode())


def _auth_up() -> bool:
    try:
        with socket.create_connection(AUTH_ADDR, timeout=0.5):
            return True
    except OSError:
        return False


def _portal_home(request: Request) -> str:
    """Portal Home: "/" through nginx; the same host on port 80 when reached on :8099 directly."""
    if _behind_proxy(request):
        return "/"
    host = request.url.hostname or ""
    if not host:
        return "/"
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    return f"http://{host}/"


def _platform_origin(request: Request) -> str:
    """Absolute portal origin (no trailing slash) for the app switcher's links."""
    if _dev_mode():
        return (os.environ.get("PUBLIC_ORIGIN") or "http://127.0.0.1:8010").rstrip("/")
    if _behind_proxy(request):
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
        host = (request.headers.get("host") or "").strip()
        if host:
            return f"{proto}://{host}"
    return _portal_home(request).rstrip("/")


def _header_state(request: Request) -> dict:
    """State for ``header_tools``: avatar menu always, app switcher only while Auth is up.

    No bell: its panel asks Notify over HTTP, and Recover has to work when apps are down.
    Signed in with the Recover password (no platform account), the avatar shows "stonepi".
    """
    user = _platform_user(request)
    header: dict = {"app": "recover", "dashboard_url": "", "apps": [], "account": None}
    if SHARED_HEADER and user is not None:
        try:
            from stonepi_auth.header import header_context

            home = _platform_origin(request) if _auth_up() else ""
            header = header_context("recover", user, home_url=home)
        except Exception:  # noqa: BLE001 — the header must never break Recover
            pass
    return {"show": False, "dot": False, "header": header, "panel": None}


def _page(request: Request, name: str, ctx: dict | None = None, status_code: int = 200):
    token = _csrf_token(request)
    data = {
        "app_version": __version__,
        "asset_rev": __asset_rev__,
        "fonts_rev": __fonts_rev__,
        "csrf_token": token,
        "portal_home": _portal_home(request),
    }
    if name != "login.html":
        state = _header_state(request)
        data["header_state"] = state
        data["header_name"] = "" if state["header"].get("account") else "stonepi"
    if ctx:
        data.update(ctx)
    response = templates.TemplateResponse(request, name, data, status_code=status_code)
    _set_csrf_cookie(response, token)
    return response


def _client_ip(request: Request) -> str:
    """Socket peer, or nginx's X-Real-IP when the request came through the local proxy.

    X-Real-IP counts only with nginx's X-StonePi-Proxy token (see _behind_proxy); any other
    loopback caller is keyed on its peer address, so they all share one "127.0.0.1" bucket.
    """
    peer = request.client.host if request.client else ""
    if _behind_proxy(request):
        real = (request.headers.get("x-real-ip") or "").strip()
        if real:
            return real
    return peer or "unknown"


def _rate_limited(request: Request) -> bool:
    now = time.time()
    limits = ((f"ip:{_client_ip(request)}", LOGIN_MAX_FAILURES_PER_IP), ("global", LOGIN_MAX_FAILURES_GLOBAL))
    for key, limit in limits:
        stamps = [t for t in _login_failures[key] if now - t < LOGIN_WINDOW_SECONDS]
        _login_failures[key] = stamps
        if len(stamps) >= limit:
            return True
    return False


def _record_failure(request: Request) -> None:
    now = time.time()
    _login_failures[f"ip:{_client_ip(request)}"].append(now)
    _login_failures["global"].append(now)


def _clear_failures(request: Request) -> None:
    _login_failures.pop(f"ip:{_client_ip(request)}", None)


def _run(cmd: list[str], timeout: float = 30) -> tuple[int, str]:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
        out = ((result.stdout or "") + (result.stderr or "")).strip()
        return result.returncode, out[-8000:]
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)


def _disk_pct() -> str:
    try:
        target = Path("/var/lib/stonepi") if Path("/var/lib/stonepi").exists() else Path("/")
        usage = os.statvfs(target)
        total = usage.f_blocks * usage.f_frsize
        free = usage.f_bavail * usage.f_frsize
        if total <= 0:
            return "n/a"
        return f"{int(round(100 * (total - free) / total))}%"
    except Exception:
        return "n/a"


def _unit_states() -> dict[str, dict[str, str]]:
    """ActiveState / UnitFileState / LoadState for every unit, in one systemctl call."""
    _code, out = _run(
        ["systemctl", "show", "--no-pager", "-p", "Id,ActiveState,UnitFileState,LoadState", *UNITS],
        timeout=10,
    )
    states: dict[str, dict[str, str]] = {}
    for block in (out or "").replace("\r\n", "\n").split("\n\n"):
        props = dict(line.split("=", 1) for line in block.strip().splitlines() if "=" in line)
        unit = (props.get("Id") or "").removesuffix(".service")
        if unit in UNITS:
            states[unit] = props
    return states


def _unit_status(props: dict[str, str]) -> tuple[str, str]:
    """(label, kind) for a unit. kind: ok | off | busy | warn | bad | muted."""
    active = (props.get("ActiveState") or "").lower()
    enabled = (props.get("UnitFileState") or "").lower()
    if (props.get("LoadState") or "").lower() == "not-found":
        return "Not installed", "off"
    if active == "active":
        return "Running", "ok"
    if active == "failed":
        return "Failed", "bad"
    if active in {"activating", "reloading"}:
        return "Starting", "busy"
    if active == "deactivating":
        return "Stopping", "busy"
    if active == "inactive":
        # Optional services (Car Thing, Kiwix) are disabled while switched off: not a problem.
        if enabled in {"disabled", "masked"}:
            return "Off", "off"
        return "Stopped", "warn"
    return "Unknown", "muted"


def _unit_rows() -> list[dict]:
    states = _unit_states()
    rows = []
    for group, units in SERVICE_GROUPS:
        for unit, name in units:
            status, kind = _unit_status(states.get(unit, {}))
            rows.append(
                {
                    "unit": unit,
                    "name": name,
                    "group": group,
                    "status": status,
                    "status_kind": kind,
                    "problem": kind in {"bad", "warn", "busy", "muted"},
                }
            )
    return rows


def _failover_on() -> bool:
    try:
        # The helper writes "on" or "off"; the file stays after failover clears.
        return FAILOVER_FLAG.read_text(encoding="utf-8", errors="replace").lower().startswith("on")
    except OSError:
        return False


def _backup_state() -> dict[str, str] | None:
    """The backup that has the apps stopped on purpose: live process, started under 30 minutes ago."""
    try:
        lines = BACKUP_MARK.read_text(encoding="utf-8", errors="replace").splitlines()
        info = dict(line.split("=", 1) for line in lines if "=" in line)
        age = time.time() - int(info["STARTED"])
        pid = int(info["PID"])
    except (OSError, KeyError, ValueError):
        return None
    if -5 <= age < BACKUP_MAX_SECONDS and (PROC_DIR / str(pid)).exists():
        return info
    return None


def _backup_running() -> bool:
    return _backup_state() is not None


def _backup_progress() -> dict:
    """{"running": False}, or also the step and an estimated percent.

    The percent is time so far against the last backup's pause. Past that it slows down and
    stops short of 100: only the apps being back finishes the bar.
    """
    info = _backup_state()
    if info is None:
        return {"running": False}
    elapsed = max(0.0, time.time() - int(info["STARTED"]))
    try:
        text = BACKUP_PAUSE_FILE.read_text(encoding="utf-8", errors="replace")
        expected = max(10, int(text.strip().removeprefix("SECONDS=")))
    except (OSError, ValueError):
        expected = BACKUP_PAUSE_DEFAULT
    ratio = elapsed / expected
    percent = 90 * ratio if ratio <= 1 else 90 + 8 * (1 - 1 / ratio)
    step = BACKUP_STEPS.get(info.get("STEP", ""), "Copying your data")
    return {"running": True, "step": step, "percent": round(percent)}


def _default_route() -> dict[str, str]:
    """{"gateway", "dev"} of the default route, or {} without one."""
    _code, out = _run(["ip", "-o", "route", "show", "default"], timeout=5)
    words = (out or "").split()
    info: dict[str, str] = {}
    for key, name in (("via", "gateway"), ("dev", "dev")):
        if key in words and words.index(key) + 1 < len(words):
            info[name] = words[words.index(key) + 1]
    return info


def _network_mode(route: dict[str, str] | None = None) -> str:
    dev = (route if route is not None else _default_route()).get("dev", "")
    if not dev:
        return "No network"
    if dev.startswith(("wlan", "wl")):
        return "Wi-Fi"
    if dev.startswith(("eth", "en")):
        return "Ethernet"
    return dev


def _summary(rows: list[dict], disk: str, failover: bool, network: str, backup: bool = False) -> dict:
    problems = [r for r in rows if r["problem"] and not r.get("paused")]
    running = sum(1 for r in rows if r["status_kind"] == "ok")
    if problems:
        n = len(problems)
        headline = f"{n} service{'' if n == 1 else 's'} need{'s' if n == 1 else ''} attention"
    elif backup:
        headline = "Backup in progress"
    else:
        headline = f"All {running} services running"
    return {
        "ok": not problems and not failover,
        "headline": headline,
        "disk": disk,
        "failover": failover,
        "network": network,
    }


def _password_is_hashed(value: str | None) -> bool:
    return (value or "").strip().startswith("$argon2")


def _hash_password(password: str) -> str:
    from argon2 import PasswordHasher

    return PasswordHasher().hash(password or "")


def _verify_password(stored: str, password: str) -> bool:
    """Accept Argon2 hashes or a legacy plaintext recover.passwd line."""
    raw = (stored or "").strip()
    if not raw:
        return False
    if _password_is_hashed(raw):
        from argon2 import PasswordHasher
        from argon2.exceptions import InvalidHashError, VerifyMismatchError

        try:
            return PasswordHasher().verify(raw, password or "")
        except (VerifyMismatchError, InvalidHashError):
            return False
    return hmac.compare_digest(raw.encode("utf-8"), (password or "").encode("utf-8"))


def _read_passwd_file() -> tuple[str, str] | None:
    for passwd_file in (PASSWD_FILE, LEGACY_PASSWD_FILE):
        if not passwd_file.is_file():
            continue
        try:
            line = passwd_file.read_text(encoding="utf-8").strip().splitlines()[0]
            if ":" in line:
                user, pw = line.split(":", 1)
                user, pw = user.strip(), pw.strip()
                if user and pw:
                    return (user, pw)
        except Exception:
            pass
    return None


def _load_passwd() -> tuple[str, str] | None:
    """recover.passwd (root 0600) is the only source on the Pi.

    The Vault is readable by every app user, so the Recover password never lives there.
    An env override is honoured only in dev (Windows run-dev or RECOVER_DEV=1).
    The file value may be an Argon2 hash (preferred) or legacy plaintext.
    """
    if _dev_mode():
        env_pw = (os.environ.get("STONEPI_RECOVER_PASSWORD") or os.environ.get(LEGACY_VAULT_KEY) or "").strip()
        if env_pw:
            return ("stonepi", env_pw)
    return _read_passwd_file()


def _signing_key(credential: str) -> bytes:
    """HMAC key material: session secret + the stored credential (hash or plaintext)."""
    secret = (
        os.environ.get("STONEPI_SESSION_SECRET")
        or os.environ.get("SESSION_SECRET")
        or credential
        or "stonepi-recover"
    )
    return hashlib.sha256(f"recover:{secret}:{credential}".encode()).digest()


def _make_session_token(credential: str) -> str:
    ts = str(int(time.time()))
    sig = hmac.new(_signing_key(credential), ts.encode(), hashlib.sha256).hexdigest()
    return f"{ts}.{sig}"


def _valid_session_token(token: str | None, credential: str) -> bool:
    if not token or "." not in token:
        return False
    ts, sig = token.split(".", 1)
    try:
        age = int(time.time()) - int(ts)
    except ValueError:
        return False
    if age < 0 or age > SESSION_MAX_AGE:
        return False
    expect = hmac.new(_signing_key(credential), ts.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expect)


def _platform_user(request: Request):
    """The signed-in platform admin (SSO cookie), or None. Never raises."""
    try:
        from stonepi_auth.session import COOKIE_NAME, decode_session
        from stonepi_vault import get_secret

        secret = (
            get_secret("STONEPI_SESSION_SECRET", env_name="STONEPI_SESSION_SECRET", default="") or ""
        ).strip() or (
            os.environ.get("STONEPI_SESSION_SECRET") or os.environ.get("SESSION_SECRET") or ""
        ).strip()
        if not secret:
            return None
        user = decode_session(request.cookies.get(COOKIE_NAME), secret)
        return user if user and getattr(user, "is_admin", False) else None
    except Exception:
        return None


def _session_admin(request: Request) -> bool:
    return _platform_user(request) is not None


def _recover_session_ok(request: Request) -> bool:
    creds = _load_passwd()
    if creds is None:
        return False
    _user, credential = creds
    return _valid_session_token(request.cookies.get(SESSION_COOKIE), credential)


class AuthRedirect(Exception):
    """Redirect unauthenticated users to the Recover login page."""


def require_recover_auth(request: Request) -> None:
    if _session_admin(request) or _recover_session_ok(request):
        return
    raise AuthRedirect()


@app.exception_handler(AuthRedirect)
async def _auth_redirect_handler(_request: Request, _exc: AuthRedirect):
    return RedirectResponse("login", status_code=303)


def _list_snapshots() -> list[dict]:
    if not Path(HELPER).exists():
        # Dev / non-Pi: surface local current if present
        local = Path("/var/backups/stonepi/current")
        if local.is_dir():
            return [{"path": str(local), "name": "local-current", "kind": "local", "status": "unknown"}]
        return []
    code, out = _run([HELPER, "list"], timeout=30)
    if code != 0 or not out.strip():
        return []
    try:
        data = json.loads(out)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _write_passwd_file(password: str) -> None:
    """Write recover.passwd atomically (Argon2 hash), created 0600 so it is never briefly world-readable."""
    stored = password if _password_is_hashed(password) else _hash_password(password)
    PASSWD_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PASSWD_FILE.with_name(PASSWD_FILE.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(f"stonepi:{stored}\n")
    try:
        tmp.chmod(0o600)
    except Exception:
        pass
    tmp.replace(PASSWD_FILE)


def _rehash_passwd_file_if_needed() -> None:
    """Upgrade a legacy plaintext recover.passwd to Argon2 on startup."""
    row = _read_passwd_file()
    if not row:
        return
    _user, stored = row
    if _password_is_hashed(stored):
        return
    try:
        _write_passwd_file(stored)
    except Exception:
        pass


def migrate_legacy_password() -> None:
    """Carry the pre-rename Recovery file forward and move any Vault copy into recover.passwd.

    Older builds kept the password in the Vault and preferred it over the file, so a Vault
    value is the one that was actually in use: write it to recover.passwd, then delete the
    Vault key(s) so app users can no longer read it.
    """
    if not PASSWD_FILE.is_file() and LEGACY_PASSWD_FILE.is_file():
        try:
            PASSWD_FILE.parent.mkdir(parents=True, exist_ok=True)
            LEGACY_PASSWD_FILE.replace(PASSWD_FILE)
            PASSWD_FILE.chmod(0o600)
        except Exception:
            pass
    try:
        from stonepi_vault import get_vault

        vault = get_vault()
        values = {key: (vault.get(key, "") or "").strip() for key in VAULT_PASSWORD_KEYS}
    except Exception:
        return
    if not any(values.values()):
        return
    password = values.get("STONEPI_RECOVER_PASSWORD") or values.get(LEGACY_VAULT_KEY) or ""
    try:
        _write_passwd_file(password)
    except Exception:
        # Keep the Vault copy until the file write succeeds, or nobody could sign in.
        return
    for key, value in values.items():
        if value:
            try:
                vault.delete(key)
            except Exception:
                pass


def ensure_recover_password() -> str | None:
    """Create recover.passwd if missing; return plaintext when newly created (file stores a hash)."""
    if PASSWD_FILE.is_file():
        return None
    password = secrets.token_urlsafe(12)
    _write_passwd_file(password)
    return password


@app.on_event("startup")
def _startup() -> None:
    migrate_legacy_password()
    ensure_recover_password()
    _rehash_passwd_file_if_needed()


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "recover", "auth_configured": _load_passwd() is not None}


@app.get("/login", response_class=HTMLResponse)
def login_get(request: Request):
    if _session_admin(request) or _recover_session_ok(request):
        return RedirectResponse("./", status_code=303)
    return _page(
        request,
        "login.html",
        {
            "username": "stonepi",
            "error": request.query_params.get("err") or "",
            "notice": LOGIN_NOTICES.get(request.query_params.get("msg") or "", ""),
        },
    )


@app.post("/login")
def login_post(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
):
    if not _csrf_valid(request, csrf_token):
        return _page(
            request,
            "login.html",
            {"username": username or "stonepi", "error": "That form expired. Try again."},
            status_code=400,
        )
    if _rate_limited(request):
        return _page(
            request,
            "login.html",
            {"username": username or "stonepi", "error": "Too many failed attempts. Wait a few minutes and try again."},
            status_code=429,
        )
    creds = _load_passwd()
    if creds is None:
        return _page(
            request,
            "login.html",
            {"username": username or "stonepi", "error": "Recover password not configured"},
            status_code=503,
        )
    expect_user, stored = creds
    user_ok = hmac.compare_digest((username or "").encode(), expect_user.encode())
    pass_ok = _verify_password(stored, password or "")
    if not (user_ok and pass_ok):
        _record_failure(request)
        return _page(
            request,
            "login.html",
            {"username": username or "stonepi", "error": "Invalid credentials"},
            status_code=401,
        )
    # Upgrade legacy plaintext file entries to Argon2 after a successful login.
    if not _password_is_hashed(stored) and not _dev_mode():
        try:
            _write_passwd_file(password or "")
            refreshed = _read_passwd_file()
            if refreshed:
                stored = refreshed[1]
        except Exception:
            pass
    _clear_failures(request)
    resp = RedirectResponse("./", status_code=303)
    resp.set_cookie(
        SESSION_COOKIE,
        _make_session_token(stored),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@app.post("/logout")
def logout(request: Request, csrf_token: str = Form("")):
    if not _csrf_valid(request, csrf_token):
        return _csrf_reject()
    # An admin signed in through the platform SSO cookie skips the Recover form, so only
    # clearing stonepi_recover would bounce straight back to the console. Sign the
    # platform session out too: through Auth (revokes it server-side) when nginx and Auth
    # are up, otherwise by clearing the platform cookies here (direct :8099, Auth down).
    via_platform = _session_admin(request)
    if via_platform and _behind_proxy(request) and _auth_up():
        target = "/auth/logout?next=" + quote("/recover/login?msg=signed-out", safe="")
        resp = RedirectResponse(target, status_code=303)
    else:
        resp = RedirectResponse("login?msg=signed-out", status_code=303)
        if via_platform:
            for name in PLATFORM_COOKIES:
                resp.delete_cookie(name, path="/")
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@app.get("/backup-status")
def backup_status():
    """No sign-in: the waiting page polls it, and it only says how far a backup is."""
    return JSONResponse(_backup_progress(), headers={"Cache-Control": "no-store"})


@app.get("/backup-progress", response_class=HTMLResponse)
def backup_progress(request: Request):
    """Where nginx sends visitors while the Dashboard is down. No sign-in needed to wait.

    Without a backup it always goes on to Recover, never back to the Dashboard: with the
    Dashboard down (or failover on) that would be a redirect loop.
    """
    progress = _backup_progress()
    if not progress["running"]:
        return RedirectResponse("./", status_code=302)
    # Set by the Dashboard's Run now: whoever started the backup goes back to its page.
    started_here = request.cookies.get(BACKUP_STARTED_COOKIE) == "1"
    back_to = _portal_home(request) + ("settings?tab=backup" if started_here else "")
    ctx = {"progress": progress, "back_to": back_to, "started_here": started_here}
    response = _page(request, "backup.html", ctx)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/", response_class=HTMLResponse)
def home(request: Request, _auth: None = Depends(require_recover_auth)):
    msg = request.query_params.get("msg") or ""
    err = request.query_params.get("err") or ""
    rows = _unit_rows()
    failover = _failover_on()
    backup = _backup_running()
    if backup:
        for r in rows:
            if r["status_kind"] in {"warn", "busy"}:
                r.update(status="Paused for backup", status_kind="busy", paused=True)
    installed = [r for r in rows if r["status"] != "Not installed"]
    groups = [{"name": group, "units": [r for r in installed if r["group"] == group]} for group, _units in SERVICE_GROUPS]
    return _page(
        request,
        "home.html",
        {
            "msg": msg,
            "err": err,
            "summary": _summary(rows, _disk_pct(), failover, _network_mode(), backup),
            "backup_running": backup,
            "problems": [r for r in rows if r["problem"]],
            "groups": [g for g in groups if g["units"]],
            "healthy_count": sum(1 for r in installed if not r["problem"]),
            "failover": failover,
            "snapshots": _list_snapshots(),
            "restore_preview": RESTORE_PREVIEW,
        },
    )


@app.post("/action")
def action(
    request: Request,
    op: str = Form(...),
    unit: str = Form(""),
    csrf_token: str = Form(""),
    _auth: None = Depends(require_recover_auth),
):
    if not _csrf_valid(request, csrf_token):
        return _csrf_reject()
    op = (op or "").strip().lower()
    unit = (unit or "").strip()
    if op != "failover-off" and _backup_running():
        return RedirectResponse(BACKUP_BUSY_URL, status_code=303)
    if op == "reboot":
        _run(["systemctl", "reboot"], timeout=5)
        return RedirectResponse("./?msg=Reboot+requested", status_code=303)
    if op == "failover-off":
        _run([HELPER, "failover-off"], timeout=30)
        return RedirectResponse("./?msg=Failover+cleared", status_code=303)
    if unit not in UNITS:
        return RedirectResponse("./?msg=Unknown+unit", status_code=303)
    if op == "restart":
        code, out = _run(["systemctl", "restart", unit])
        msg = f"Restarted {unit}" if code == 0 else f"Restart failed: {out[:200]}"
    elif op == "stop":
        if unit in {"stonepi-auth", "nginx", "stonepi-recover"}:
            return RedirectResponse("./?msg=Refusing+to+stop+critical+unit", status_code=303)
        code, out = _run(["systemctl", "stop", unit])
        msg = f"Stopped {unit}" if code == 0 else f"Stop failed: {out[:200]}"
    else:
        msg = "Unknown action"
    return RedirectResponse("./?msg=" + msg.replace(" ", "+"), status_code=303)


def _resolve_backup_path(raw: str) -> Path | None:
    """Resolve symlinks and '..', then accept only the local current copy or a USB snapshot dir."""
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        resolved = Path(raw).resolve(strict=True)
        local = LOCAL_BACKUP_DIR.resolve()
        usb_root = USB_BACKUP_ROOT.resolve()
    except (OSError, RuntimeError):
        return None
    if not resolved.is_dir():
        return None
    if resolved == local:
        return resolved
    if resolved != usb_root and resolved.is_relative_to(usb_root):
        return resolved
    return None


@app.post("/restore")
def restore(
    request: Request,
    path: str = Form(""),
    csrf_token: str = Form(""),
    _auth: None = Depends(require_recover_auth),
):
    if not _csrf_valid(request, csrf_token):
        return _csrf_reject()
    if _backup_running():
        return RedirectResponse(BACKUP_BUSY_URL, status_code=303)
    target = _resolve_backup_path(path)
    if target is None:
        return RedirectResponse("./?err=Invalid+backup+path", status_code=303)
    code, out = _run([HELPER, "restore", str(target)], timeout=1800)
    if code == 0:
        return RedirectResponse("./?msg=Restore+complete.+Check+Destinations.", status_code=303)
    # stonepi-restore puts the one-line reason here; its output starts with the check's OK lines.
    try:
        reason = RESTORE_REASON_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        reason = ""
    detail = quote_plus((reason or out or "Restore failed")[:280])
    return RedirectResponse(f"./?err={detail}", status_code=303)


# Mask common secret shapes in journal snippets shown to Recover operators.
_LOG_REDACT = (
    (re.compile(r"(?i)\b(authorization:\s*bearer\s+)\S+"), r"\1***"),
    (
        re.compile(
            r"(?i)\b([\w-]*(?:password|passwd|secret|token|api[_-]?key|refresh_token|client_secret)\s*[=:]\s*)\S+"
        ),
        r"\1***",
    ),
    (re.compile(r"(?i)(/[^\s\"']*?(?:token|secret|key|passwd)[^\s\"']*=)[^&\s\"']+"), r"\1***"),
)


def redact_log_text(text: str) -> str:
    """Strip password/token-like values from journal text before it hits the browser."""
    if not text:
        return text
    out = text
    for pattern, repl in _LOG_REDACT:
        out = pattern.sub(repl, out)
    return out


@app.get("/logs", response_class=HTMLResponse)
def logs(request: Request, unit: str = "", _auth: None = Depends(require_recover_auth)):
    """One unit's journal (?unit=), or by default the failed units, else the core four."""
    rows = _unit_rows()
    chosen = unit if unit in UNITS else ""
    if chosen:
        units = [chosen]
    else:
        units = [r["unit"] for r in rows if r["status_kind"] == "bad"] or list(DEFAULT_LOG_UNITS)
    args = ["journalctl", "--no-pager", "-n", "120" if chosen else "80"]
    for u in units:
        args.extend(["-u", u])
    _code, out = _run(args, timeout=15)
    names = {r["unit"]: r["name"] for r in rows}
    return _page(
        request,
        "logs.html",
        {
            "log_text": redact_log_text(out or "(empty)"),
            "chosen": chosen,
            "showing": ", ".join(names.get(u, u) for u in units),
            "groups": [{"name": g, "units": [r for r in rows if r["group"] == g]} for g, _units in SERVICE_GROUPS],
        },
    )


def _tailscale_summary() -> str:
    if not shutil.which("tailscale"):
        return "Not installed"
    code, out = _run(["tailscale", "status", "--json"], timeout=10)
    try:
        state = str(json.loads(out).get("BackendState") or "")
    except (ValueError, AttributeError):
        return "Not answering" if code else "Unknown"
    return {"Running": "Up", "Stopped": "Stopped", "NeedsLogin": "Needs sign-in"}.get(state, state or "Unknown")


def _network_summary() -> list[tuple[str, str]]:
    """Readable lines above the raw output: connection, addresses, router, Tailscale."""
    route = _default_route()
    _code, addrs = _run(["hostname", "-I"], timeout=5)
    gateway = route.get("gateway", "")
    if gateway:
        code, _out = _run(["ping", "-c", "1", "-W", "2", gateway], timeout=5)
        router = f"{gateway} · {'reachable' if code == 0 else 'not answering'}"
    else:
        router = "None (no default route)"
    return [
        ("Connection", _network_mode(route) + (f" ({route['dev']})" if route.get("dev") else "")),
        ("Addresses", " · ".join((addrs or "").split()) or "None"),
        ("Router", router),
        ("Tailscale", _tailscale_summary()),
    ]


@app.get("/network", response_class=HTMLResponse)
def network(request: Request, _auth: None = Depends(require_recover_auth)):
    parts = []
    for cmd in (
        ["hostname", "-I"],
        ["ip", "-br", "addr"],
        ["tailscale", "status", "--json"] if shutil.which("tailscale") else ["echo", "tailscale not installed"],
    ):
        _code, out = _run(cmd, timeout=10)
        parts.append("$ " + " ".join(cmd) + "\n" + (out or ""))
    return _page(request, "network.html", {"net_text": "\n".join(parts), "net_summary": _network_summary()})
