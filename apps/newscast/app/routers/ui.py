import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app import __asset_rev__, __github__, __github_user__, __version__
from app.auth import (
    attach_session,
    clear_login_failures,
    clear_session,
    credentials_match,
    effective_user_id,
    is_signed_in,
    login_rate_limited,
    record_login_failure,
    login_location,
    logout_location,
    may_add_custom_sources,
    require_csrf,
    require_user,
    request_is_https,
    resolve_login_identity,
    safe_next,
    session_from_request,
    session_is_admin,
)
from app.config import ROOT_DIR, env
from stonepi_auth.brand import brand_color, fonts_rev, manifest_icons
from stonepi_auth import is_public_exposure
from stonepi_auth.alerts import add_shared_templates, bell_context, notifications_card_context
from stonepi_auth.http import portal_home_url
from app.db import get_db
from app.models import Feed, LibraryFile, Story, SyncTask, User, utcnow
from app.services import article_links, backup, favicon, hostname, i18n, library, ntfy, paper_naming, passwords, qrcode, reader_config, reader_push, settings, tls, translate, update
from app.services import users as users_service
from app.services import user_settings as user_settings_service
from app.services.briefing import (
    briefing_day_label,
    briefing_day_options,
    briefing_path,
    briefing_publish_at,
    canonical_briefing_day,
    current_saved_stories,
    current_starred_stories,
    current_stories,
    format_published,
    normalize_publish_at,
    paper_status,
    publish_daily_briefing,
    search_outlets,
    search_stories,
    story_breakdown,
)
from app.services.health import feed_health, feed_health_label
from app.services.system_stats import status_health
from app.services.delivery import delivery_status
from app.services.schedule import PAPER_PREP_LEAD_MINUTES, feed_is_muted, normalize_optional_clock
from app.services import saved as saved_articles
from app.services.catalog import catalog_with_status, grouped_catalog
from app.services import catalog as catalog_service
from app.services.categories import category_labels, list_categories, group_feeds_by_category
from app.services.ai import card_labels
from app.services.ingest import request_stop, snapshot, start_ingest
from app.services.text_cleanup import TEXT_CLEANUP_CHOICES, normalize_text_cleanup
from app.services import categories as category_service
from app.services import packages as package_service
from stonepi_auth.csrf import csrf_from_request, csrf_ok, set_csrf_cookie
from stonepi_auth.session import COOKIE_NAME, CSRF_COOKIE

public = APIRouter()
router = APIRouter(dependencies=[Depends(require_user), Depends(require_csrf)])
templates = Jinja2Templates(directory=str(ROOT_DIR / "app" / "templates"))
templates.env.globals.update(asset_rev=__asset_rev__, fonts_rev=fonts_rev())
add_shared_templates(templates.env)
logger = logging.getLogger("newscast.ui")

SETTINGS_TABS = (
    ("device", "General"),
    ("publication", "Publication"),
    ("schedule", "Schedule"),
    ("filters", "Filters"),
    ("translation", "Translation"),
    ("llm", "AI"),
    ("reader", "Reader"),
    ("notifications", "Notifications"),
    ("categories", "Categories"),
    ("catalog", "Catalog"),
    ("users", "Users"),
    ("backup", "Backup/Restore"),
    ("update", "Update"),
    ("about", "About"),
)
SETTINGS_TAB_KEYS = {key for key, _label in SETTINGS_TABS}
# Instance / household controls — non-admins never see these tabs. Filters and
# Translation hold only household-wide keys (read globally by the briefing and ingest).
ADMIN_ONLY_SETTINGS_TABS = frozenset(
    {"schedule", "filters", "translation", "llm", "categories", "catalog", "users", "backup", "update"}
)
# Owned by the StonePi dashboard when SSO is configured.
PLATFORM_HIDDEN_SETTINGS_TABS = frozenset({"users", "update"})
PLATFORM_MANAGED_MESSAGE = "Household accounts and updates are managed in StonePi."
USER_SETTINGS_TABS = tuple(
    (key, label) for key, label in SETTINGS_TABS if key not in ADMIN_ONLY_SETTINGS_TABS
)
SETTINGS_TAB_ALIASES = {"access": "device"}
SETTINGS_SAVE_TABS = {
    "device",
    "publication",
    "schedule",
    "filters",
    "translation",
    "llm",
    "reader",
    "update",
}
SETTINGS_LEDES = {
    "device": "Admin login, hostname, HTTPS, and the Home or Work name for this copy. Theme is under Appearance in your avatar menu.",
    "publication": "How the paper is named, how many stories it keeps, category mix, and which topics get their own OPDS papers.",
    "schedule": "How often sources refresh, and when today’s newspaper freezes for the reader.",
    "filters": "Words to keep or drop across every source. A feed can add more on Feeds.",
    "translation": "Choose the language Translate feeds land in. Whether Google or AI translates is on the AI tab.",
    "llm": "Optional. Use AI for summaries, translation and importance scoring. NewsCast works fully without it. The models are set up for the whole Pi in Dashboard.",
    "reader": "Your reader device: Xteink with CrossPoint or CrossInk, or Kobo with KOReader. Host, upload folder, and push when on Wi-Fi are per account.",
    "notifications": "Your phone alerts when your paper is published or reaches your reader.",
    "categories": "Built-in groups stay. Add a country or topic, then fill it from Catalog.",
    "catalog": "Import a country or industry package, or export one of your categories as JSON to share.",
    "users": "Household accounts. Edit each person’s access, reset passwords, or show a one-time login QR.",
    "backup": "Download or restore a zip of the database, Send library, and .env, or roll back the last app.",
    "update": "Check GitHub Releases and install a newer zip.",
    "about": "App name, description, GitHub, and the version running here.",
}
# Short hub row subtexts (phone/tablet grouped list).
SETTINGS_HUB_SUBTEXTS = {
    "device": "Instance name, language, network.",
    "publication": "Naming, story count, category mix.",
    "schedule": "Refresh interval and publish time.",
    "filters": "Words to keep or drop.",
    "translation": "Target language for Translate feeds.",
    "llm": "Optional AI: summaries, scoring, translation.",
    "reader": "Device, catalog login, and sync.",
    "notifications": "Your phone alerts.",
    "categories": "Topics that shape the paper.",
    "catalog": "Import packages and approvals.",
    "users": "Household accounts and access.",
    "backup": "Download, restore, or roll back.",
    "update": "Check GitHub Releases.",
    "about": "Version and project links.",
}
SETTINGS_HUB_LEDE = "Everything that shapes your paper, in one place."
# Phone/tablet hub groups: (id, label, tab keys in order).
SETTINGS_GROUPS = (
    ("your_paper", "Your paper", ("publication", "schedule", "filters", "categories", "catalog")),
    ("intelligence", "Intelligence", ("translation", "llm")),
    ("delivery", "Delivery", ("reader", "notifications")),
    ("app", "App", ("device", "users", "backup", "update", "about")),
)
# Multi-card sections: tab → ((panel_id, label, card_ids), ...)
# Single-card tabs omit an entry (or use an empty tuple) so the sub-chip row is skipped.
SETTINGS_SECTION_PANELS: dict[str, tuple[tuple[str, str, tuple[str, ...]], ...]] = {
    "device": (
        ("access", "Access", ("access",)),
        ("network", "Network", ("network",)),
        ("interface", "Interface", ("interface",)),
        ("view", "View options", ("view",)),
        ("frontpage", "Front page", ("frontpage",)),
    ),
    "publication": (
        ("naming", "Naming", ("naming",)),
        ("stories", "Stories", ("stories",)),
        ("topics", "Topics", ("topics-mix", "topics-opds")),
        ("x3", "X3 layout", ("x3",)),
    ),
    "schedule": (
        ("refresh", "Refresh", ("refresh",)),
        ("publish", "Publish", ("publish",)),
    ),
    "catalog": (
        ("packages", "Packages", ("packages",)),
        ("approvals", "Approvals", ("approvals",)),
    ),
    "reader": (
        ("device", "Device", ("reader-device",)),
        ("sync", "Sync", ("reader-sync",)),
    ),
    "users": (
        ("people", "People", ("people",)),
        ("add", "Add", ("add",)),
    ),
    "update": (
        ("repo", "Repo", ("repo",)),
        ("install", "Install", ("install",)),
    ),
}
# L2 list icons — match the section-heading icons on each panel card.
SETTINGS_PANEL_ICONS: dict[str, str] = {
    "access": "security",
    "network": "network",
    "interface": "translation",
    "view": "sliders",
    "frontpage": "publication",
    "naming": "publication",
    "stories": "today",
    "topics": "categories",
    "x3": "reader",
    "refresh": "schedule",
    "publish": "send",
    "packages": "files",
    "approvals": "catalog",
    "device": "reader",
    "sync": "update",
    "connection": "network",
    "people": "users",
    "add": "users",
    "repo": "update",
    "install": "update",
}
# Short L2 row subtexts (phone/tablet section list).
SETTINGS_PANEL_SUBTEXTS: dict[str, str] = {
    "access": "Admin login and password",
    "network": "Hostname and LAN HTTPS",
    "interface": "Language and PaywallSkip",
    "view": "Briefing open link and label",
    "frontpage": "Start on and side boxes",
    "naming": "Paper title pattern",
    "stories": "How many stories to keep",
    "topics": "Category mix and OPDS",
    "x3": "E-ink layout options",
    "refresh": "Global feed interval",
    "publish": "Daily paper time",
    "packages": "Import feed packages",
    "approvals": "Pending catalog requests",
    "device": "Reader host and folder",
    "sync": "Push when online",
    "connection": "Manage your personal alerts",
    "people": "Household accounts",
    "add": "Create a new account",
    "repo": "GitHub release source",
    "install": "Install or check updates",
}


def platform_managed_settings() -> bool:
    return bool(env.stonepi_session_secret.strip())


def normalize_settings_tab(value: str | None) -> str:
    key = SETTINGS_TAB_ALIASES.get((value or "").strip().lower(), (value or "").strip().lower())
    return key if key in SETTINGS_TAB_KEYS else "device"


def settings_tabs_for(
    role: str | None,
    *,
    platform_managed: bool | None = None,
) -> tuple[tuple[str, str], ...]:
    tabs = SETTINGS_TABS if role == "admin" else USER_SETTINGS_TABS
    if platform_managed is None:
        platform_managed = platform_managed_settings()
    if platform_managed:
        tabs = tuple((key, label) for key, label in tabs if key not in PLATFORM_HIDDEN_SETTINGS_TABS)
    else:
        # Phone alerts only exist under StonePi sign-in (Notify + the Notifications page).
        tabs = tuple((key, label) for key, label in tabs if key != "notifications")
    return tabs


def settings_groups_for(
    role: str | None,
    *,
    platform_managed: bool | None = None,
) -> tuple[tuple[str, str, tuple[tuple[str, str, str], ...]], ...]:
    """Grouped hub rows: (group_id, label, ((tab_key, tab_label, subtext), ...))."""
    allowed = {key: label for key, label in settings_tabs_for(role, platform_managed=platform_managed)}
    groups: list[tuple[str, str, tuple[tuple[str, str, str], ...]]] = []
    for group_id, label, tab_keys in SETTINGS_GROUPS:
        rows = tuple(
            (key, allowed[key], SETTINGS_HUB_SUBTEXTS.get(key, SETTINGS_LEDES.get(key, "")))
            for key in tab_keys
            if key in allowed
        )
        if rows:
            groups.append((group_id, label, rows))
    return tuple(groups)


def settings_section_panels_for(
    tab: str,
    *,
    is_admin: bool = False,
    platform_managed: bool = False,
) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """Visible sub-chips for a section. Empty when ≤1 chip (skip the row)."""
    panels = SETTINGS_SECTION_PANELS.get(tab, ())
    if tab == "device":
        filtered: list[tuple[str, str, tuple[str, ...]]] = []
        for panel_id, label, cards in panels:
            if panel_id == "access" and not (is_admin and not platform_managed):
                continue
            if panel_id == "network" and not is_admin:
                continue
            filtered.append((panel_id, label, cards))
        panels = tuple(filtered)
    if tab == "publication" and not is_admin:
        # Members only keep their own "include saved long-reads" toggle (Stories card).
        panels = tuple(panel for panel in panels if panel[0] == "stories")
    if len(panels) <= 1:
        return ()
    return panels


def normalize_settings_panel(
    tab: str,
    value: str | None,
    *,
    is_admin: bool = False,
    platform_managed: bool = False,
) -> str | None:
    panels = settings_section_panels_for(
        tab, is_admin=is_admin, platform_managed=platform_managed
    )
    if not panels:
        return None
    key = (value or "").strip().lower()
    if not key:
        return None
    if any(panel_id == key for panel_id, _label, _cards in panels):
        return key
    return panels[0][0]


def normalize_settings_tab_for_role(
    value: str | None,
    role: str | None,
    *,
    platform_managed: bool | None = None,
) -> str:
    key = normalize_settings_tab(value)
    allowed = {tab for tab, _ in settings_tabs_for(role, platform_managed=platform_managed)}
    return key if key in allowed else "device"


def _session_can_view_status(db: Session, request: Request) -> bool:
    session = session_from_request(request)
    if not session:
        return False
    if session.role == "admin":
        return True
    user = db.get(User, session.user_id) if session.user_id else None
    return users_service.user_may_view_status(user)


DEVICE_NEXT = {"/device?tab=status", "/device?tab=send", "/device?tab=library", "/status", "/library"}
SOURCES_NEXT = {"/sources?tab=feeds", "/sources?tab=catalog", "/feeds", "/catalog"}


def _normalize_device_next(nxt: str) -> str:
    if nxt in {"/status", "/device?tab=status"}:
        return "/device?tab=status"
    if nxt in {"/library", "/device?tab=library"}:
        return "/device?tab=library"
    return nxt


def _normalize_sources_next(nxt: str) -> str:
    if nxt in {"/catalog", "/sources?tab=catalog"}:
        return "/sources?tab=catalog"
    return "/sources?tab=feeds"


def _reader_redirect_next(db: Session, request: Request, next_value: str, *, default: str = "/device?tab=send") -> str:
    nxt = safe_next(next_value)
    if nxt not in DEVICE_NEXT:
        nxt = default
    nxt = _normalize_device_next(nxt)
    if nxt == "/device?tab=status" and not _session_can_view_status(db, request):
        return "/device?tab=send"
    return nxt


def settings_path(tab: str | None = "device", panel: str | None = None) -> str:
    path = f"/settings?tab={normalize_settings_tab(tab)}"
    if panel:
        path = f"{path}&panel={panel.strip().lower()}"
    return path


def _is_admin(request: Request) -> bool:
    return session_is_admin(session_from_request(request))


def _current_user_id(request: Request) -> int:
    return effective_user_id(session_from_request(request))


def _owned(db: Session, model, item_id: int, request: Request):
    """Row ``item_id`` of ``model`` if it belongs to the signed-in account, else None.

    Another household member's row is treated exactly like a missing one, so
    per-item actions never confirm, change, or delete someone else's data.
    Admins included: no page acts on other members' items.
    """
    item = db.get(model, item_id)
    if item is None or int(getattr(item, "user_id", None) or 1) != _current_user_id(request):
        return None
    return item


def _resolve_page_lang(request: Request, db: Session) -> str:
    session = session_from_request(request)
    user_id = session.user_id if session else None
    return settings.resolve_ui_lang(db, user_id=user_id)


def _login_render(request: Request, db: Session, context: dict, *, status_code: int = 200):
    return render(request, "login.html", {**context, "request": request}, status_code=status_code, db=db)


def render(request: Request, name: str, context: dict, *, status_code: int = 200, db: Session | None = None):
    """TemplateResponse with ui_lang, t/_ helpers, and JS i18n bundle."""
    ctx = dict(context)
    lang = ctx.get("ui_lang")
    if not lang:
        lang = _resolve_page_lang(request, db) if db is not None else settings.DEFAULT_UI_LANG
    t_fn = i18n.make_t(lang)
    ctx["ui_lang"] = lang
    ctx["t"] = t_fn
    ctx["_"] = t_fn
    ctx.setdefault("i18n_js", i18n.js_bundle(lang))
    ctx.setdefault("stonepi_prefix", (env.stonepi_prefix or "").rstrip("/"))
    # Every page's POST forms carry this; require_csrf checks it against the cookie.
    token = csrf_from_request(request.cookies)
    ctx["csrf_token"] = token
    response = templates.TemplateResponse(request, name, ctx, status_code=status_code)
    set_csrf_cookie(response, token, secure=request_is_https(request, db))
    return response


def _story_categories(db: Session, user_id: int | None = None) -> dict[str, str]:
    query = db.query(Feed)
    if user_id is not None:
        query = query.filter(Feed.user_id == user_id)
    return {feed.name: feed.category for feed in query.all()}


def _ingest_for(request: Request, db: Session) -> dict:
    """Refresh status as this caller may see it: own feed stats, Stop only for their own run."""
    from app.routers.stories import scoped_snapshot

    data = scoped_snapshot(db, request)
    session = session_from_request(request)
    if not session_is_admin(session):
        mine = session is not None and data.get("started_by") == _current_user_id(request)
        data["stoppable"] = bool(data.get("stoppable") and mine)
    return data


def _ai_tab_context(db: Session, base: dict) -> dict:
    """Settings → AI: the master switch, the three choices and which model each uses now."""
    from app.services import ai as ai_mod

    rows = []
    for key, fn, label in (
        ("summary", ai_mod.FN_SUMMARY, "Summaries"),
        ("translate", ai_mod.FN_TRANSLATE, "Translation"),
        ("importance", ai_mod.FN_IMPORTANCE, "Importance"),
    ):
        rows.append({"key": key, "label": label, "first": ai_mod.first_model(fn)})
    home = (base.get("stonepi_home_url") or "").rstrip("/")
    return {
        "ai_available": ai_mod.platform_available(),
        "ai_enabled_setting": settings.get_value(db, "ai_enabled") == "1",
        "ai_summaries_choice": settings.get_value(db, "ai_summaries"),
        "ai_importance_choice": settings.get_value(db, "ai_importance"),
        "ai_summary_choices": ai_mod.SUMMARY_CHOICES,
        "ai_importance_choices": ai_mod.IMPORTANCE_CHOICES,
        "ai_models_now": {row["key"]: row["first"] for row in rows},
        "dashboard_ai_url": f"{home}/settings?tab=ai" if home else "/settings?tab=ai",
    }


def _base_context(request: Request, db: Session, active: str) -> dict:
    from app.auth import _platform_user
    from stonepi_auth.session import factory_admin_warning

    from app.services.ai import FN_SUMMARY, ai_settings, first_model

    ingest = _ingest_for(request, db)
    ai = ai_settings(db)
    first = first_model(FN_SUMMARY) if ai.enabled else None
    uid = _current_user_id(request)
    session = session_from_request(request)
    lang = settings.resolve_ui_lang(db, user_id=session.user_id if session else None)
    managed = platform_managed_settings()
    platform_user = _platform_user(request) if managed else None
    if managed:
        factory = factory_admin_warning(platform_user)
    else:
        factory = settings.using_factory_admin(db)
    home_url = portal_home_url(request, env.stonepi_public_origin)
    return {
        "request": request,
        "active": active,
        "ingest": ingest,
        # AI tags only show where AI is actually on: the master switch is on AND the
        # choice uses it. Hints explain where AI can be used either way.
        "ai": ai,
        "ai_on": ai.enabled,
        "ai_local": bool(first and first["local"]),
        "global_translate_llm": ai.translate,
        "using_factory_admin": factory,
        "app_name": "NewsCast",
        "app_version": __version__,
        "asset_rev": __asset_rev__,
        "app_github_user": __github_user__,
        "app_github": __github__,
        "homescreen_name": hostname.homescreen_name(db),
        "favicons": favicon.map_for_feeds(db.query(Feed).filter(Feed.user_id == uid).all()),
        "session_role": session.role if session else "user",
        "session_username": session.username if session else "",
        "can_view_status": _session_can_view_status(db, request),
        "reader_setup_nudge": reader_config.needs_setup_nudge(db, uid) if session else False,
        "ui_lang": lang,
        "article_link_label": article_links.article_link_label(db, uid if session else None),
        "paywall_skip_enabled": article_links.paywall_skip_enabled(db),
        "stonepi_prefix": (env.stonepi_prefix or "").rstrip("/"),
        "stonepi_home_url": home_url,
        "platform_managed": managed,
        "platform_user": platform_user,
        "alerts_bell_state": bell_context(
            platform_user,
            session_cookie=request.cookies.get(COOKIE_NAME),
            home_url=home_url,
            enabled=managed,
            app_id="newscast",
        ),
    }


@public.get("/healthz")
def healthz():
    return JSONResponse({"ok": True, "service": "newscast"})


def _panel_headlines(db: Session, limit: int) -> dict:
    """Car Thing panel extras for ``/api/display?items=N``: the household admin's latest stories."""
    from datetime import datetime, timezone

    from sqlalchemy import or_

    from app.models import Story, User

    admin = db.query(User).filter(User.role == "admin").order_by(User.id.asc()).first()
    if admin is None:
        return {"card": {"headline": "No stories yet", "sub": ""}, "items": [], "refresh_s": 300}
    now = datetime.now(timezone.utc)
    stories = (
        db.query(Story)
        .filter(Story.user_id == admin.id, or_(Story.expires_at.is_(None), Story.expires_at > now))
        .order_by(Story.published_at.desc().nullslast(), Story.created_at.desc())
        .limit(max(1, min(50, limit)))
        .all()
    )
    items = []
    for story in stories:
        stamp = story.published_at or story.created_at
        when = ""
        if stamp is not None:
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            when = stamp.astimezone().strftime("%a %H:%M")
        items.append(
            {
                "id": str(story.id),
                "title": (story.title or "").strip()[:120],
                "sub": " · ".join(p for p in ((story.source_name or "").strip(), when) if p),
                "badge": "",
                "detail": (story.summary or story.raw_excerpt or "").strip()[:1500],
            }
        )
    lead = items[0] if items else None
    return {
        "card": {"headline": lead["title"] if lead else "No stories yet", "sub": lead["sub"] if lead else ""},
        "items": items,
        "refresh_s": 300,
    }


@public.get("/api/display")
def display_status(db: Annotated[Session, Depends(get_db)], items: int = 0):
    """Compact household stats for StonePi → TRMNL overview push."""
    from datetime import datetime, timezone

    from app.models import Feed

    feeds = db.query(Feed).filter(Feed.enabled.is_(True)).all()
    latest = None
    for feed in feeds:
        stamp = feed.last_fetched_at
        if stamp is None:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if latest is None or stamp > latest:
            latest = stamp
    updated = "—"
    if latest is not None:
        seconds = int((datetime.now(timezone.utc) - latest.astimezone(timezone.utc)).total_seconds())
        if seconds < 0:
            updated = "Just now"
        elif seconds < 3600:
            updated = f"{max(1, seconds // 60)}m ago"
        elif seconds < 86400:
            updated = f"{seconds // 3600}h ago"
        elif seconds < 86400 * 2:
            updated = "Yesterday"
        else:
            updated = f"{seconds // 86400}d ago"
    payload = {"ok": True, "feeds": len(feeds), "updated": updated}
    if items > 0:  # Car Thing panel lists; the plain call (Dashboard tile, TRMNL) is unchanged
        payload.update(_panel_headlines(db, items))
    return JSONResponse(payload)


@public.get("/login")
def login_page(request: Request, db: Annotated[Session, Depends(get_db)], next: str = "/"):
    nxt = safe_next(next)
    if env.stonepi_session_secret.strip():
        if is_signed_in(request):
            return RedirectResponse(nxt, status_code=303)
        return RedirectResponse(login_location(nxt), status_code=303)
    if is_signed_in(request):
        return RedirectResponse(nxt, status_code=303)
    return _login_render(
        request,
        db,
        {
            "next": nxt,
            "error": None,
            "username": "",
            "using_factory_admin": settings.using_factory_admin(db),
            "app_version": __version__,
            "asset_rev": __asset_rev__,
            "homescreen_name": hostname.homescreen_name(db),
        },
    )


@public.get("/manifest.webmanifest")
def web_manifest(db: Annotated[Session, Depends(get_db)]):
    name = hostname.homescreen_name(db)
    return JSONResponse(
        {
            "name": name,
            "short_name": name,
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": brand_color("canvas"),
            "theme_color": brand_color("surface"),
            "icons": manifest_icons("newscast"),
        },
        media_type="application/manifest+json",
    )


@public.post("/login")
def login_submit(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
    csrf_token: Annotated[str, Form()] = "",
):
    nxt = safe_next(next)
    name = username.strip()
    login_ctx = {
        "next": nxt,
        "username": name,
        "using_factory_admin": settings.using_factory_admin(db),
        "app_version": __version__,
        "asset_rev": __asset_rev__,
        "homescreen_name": hostname.homescreen_name(db),
    }
    if not csrf_ok(request.cookies.get(CSRF_COOKIE), csrf_token):
        return _login_render(
            request,
            db,
            {**login_ctx, "error": "That sign-in form expired. Refresh and try again."},
            status_code=400,
        )
    if login_rate_limited(request, name):
        return _login_render(
            request,
            db,
            {**login_ctx, "error": "Too many failed attempts. Wait a few minutes and try again."},
            status_code=429,
        )
    if credentials_match(db, name, password):
        clear_login_failures(request, name)
        identity = resolve_login_identity(db, name)
        response = RedirectResponse(nxt, status_code=303)
        attach_session(
            response,
            identity.username,
            user_id=identity.user_id,
            role=identity.role,
            secure=request_is_https(request, db),
        )
        return response
    record_login_failure(request, name)
    return _login_render(
        request,
        db,
        {**login_ctx, "error": "That username or password is not right."},
    )


@public.get("/login/token/{token}")
def login_via_token(token: str, request: Request, db: Annotated[Session, Depends(get_db)], next: str = "/"):
    nxt = safe_next(next)
    user = users_service.consume_login_token(db, token)
    if user is None:
        return render(
            request,
            "login.html",
            {
                "request": request,
                "next": nxt,
                "error": "That login link is invalid or has expired.",
                "username": "",
                "using_factory_admin": settings.using_factory_admin(db),
                "app_version": __version__,
                "asset_rev": __asset_rev__,
                "homescreen_name": hostname.homescreen_name(db),
            },
            status_code=401,
            db=db,
        )
    response = RedirectResponse(nxt, status_code=303)
    attach_session(
        response,
        user.username,
        user_id=user.id,
        role=user.role,
        secure=request_is_https(request, db),
    )
    return response


@public.api_route("/logout", methods=["GET", "POST"])
def logout_submit():
    response = RedirectResponse(logout_location(), status_code=303)
    clear_session(response)
    return response


@router.get("/")
def home_page(request: Request, db: Annotated[Session, Depends(get_db)], day: str = "today"):
    """NewsCast's entry point: the Briefing, or the front page for people who chose
    Start on: Front page. Old ``/?day=...`` links still open the Briefing for that day."""
    from app.services import front_page

    if not request.query_params and front_page.start_on(db, _current_user_id(request)) == "paper":
        # PrefixMiddleware adds /news on the Pi, as for every other redirect.
        return RedirectResponse("/paper", status_code=303)
    return briefing_page(request, db, day)


@router.get("/briefing")
def briefing_page(request: Request, db: Annotated[Session, Depends(get_db)], day: str = "today"):
    uid = _current_user_id(request)
    briefing_day = canonical_briefing_day(day)
    stories = [story for story in current_stories(db, day=briefing_day, user_id=uid) if not story.saved]
    categories = _story_categories(db, uid)
    icons = favicon.map_for_feeds(db.query(Feed).filter(Feed.user_id == uid).all())
    icons.update(favicon.map_for_stories(stories))
    feeds_by_name = {feed.name: feed for feed in db.query(Feed).filter(Feed.user_id == uid).all()}
    for story in stories:
        story.category = categories.get(story.source_name, "news")
        story.published_label = format_published(story.published_at or story.created_at)
        story.favicon = favicon.lookup(
            icons,
            story.source_name,
            story.canonical_url,
            favicon.host_key(story.canonical_url),
            favicon.host_key(favicon.homepage_url(story.canonical_url)),
        )
        story.open_url = article_links.story_open_url(db, story, feeds_by_name)
        feed = feeds_by_name.get(story.source_name)
        story.is_summary = True if feed is None else bool(getattr(feed, "summarize", True))
        story.feed_type = (getattr(feed, "type", None) or "rss") if feed else "rss"
        story.ai_labels = card_labels(story)
    return render(
        request,
        "briefing.html",
        {
            **_base_context(request, db, "briefing"),
            "stories": stories,
            "category_labels": category_labels(db),
            "retention_days": env.story_retention_days,
            "briefing_day": briefing_day,
            "briefing_day_label": briefing_day_label(briefing_day),
            "briefing_day_options": briefing_day_options(db, user_id=uid),
            "paper": paper_status(db, user_id=uid),
            "briefing_article_open_enabled": article_links.briefing_article_open_enabled(db, uid),
            "briefing_article_open_button": article_links.briefing_article_open_button(db, uid),
        },
        db=db,
    )


@router.post("/stories/{story_id}/favourite")
def toggle_favourite(
    story_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    day: Annotated[str, Form()] = "today",
    next: Annotated[str, Form()] = "",
):
    """The star: save a story to Saved (kept until unstarred), or remove it again."""
    story = _owned(db, Story, story_id, request)
    nxt = "/saved" if next == "/saved" else (_front_next(next) or briefing_path(day))
    if story is None:
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": "Story not found."}, status_code=404)
        return RedirectResponse(nxt, status_code=303)
    story.favourited = not bool(story.favourited)
    db.commit()
    if _wants_json(request):
        return JSONResponse(
            {
                "ok": True,
                "favourited": story.favourited,
                "message": "Saved. It's on the Saved tab." if story.favourited else "Removed from Saved.",
            }
        )
    return RedirectResponse(nxt, status_code=303)


@router.post("/stories/{story_id}/longread")
def save_story_longread(
    story_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    day: Annotated[str, Form()] = "today",
    next: Annotated[str, Form()] = "",
):
    story = _owned(db, Story, story_id, request)
    nxt = _front_next(next) or briefing_path(day)
    if story is None:
        return _form_error(request, "Story not found.", nxt, 404)
    if story.saved:
        if _wants_json(request):
            return JSONResponse({"ok": True, "saved": True, "message": "Already on Saved."})
        return RedirectResponse("/saved", status_code=303)
    try:
        saved_articles.save_article(
            db, story.canonical_url, "7", "", origin=saved_articles.ORIGIN_BRIEFING, user_id=story.user_id
        )
    except ValueError as exc:
        return _form_error(request, str(exc), nxt)
    if _wants_json(request):
        return JSONResponse({"ok": True, "saved": True, "message": "Saved as a long-read."})
    return RedirectResponse("/saved", status_code=303)


def _front_next(value: str) -> str:
    """A front page URL to go back to after a story action (no-JS forms), or ""."""
    raw = (value or "").strip()
    if raw != "/paper" and not raw.startswith("/paper?"):
        return ""
    return "/paper" if "//" in raw or "\\" in raw else raw


def _paper_day(key: str, uid: int, today: date) -> tuple[date, str, list[date]]:
    """(day to show, note, back issues) for the Paper source."""
    from app.services import front_page
    from app.services.briefing import ISO_DAY_RE

    papers = front_page.available_papers(user_id=uid)
    raw = (key or "today").strip().lower()
    if raw == "yesterday":
        target = today - timedelta(days=1)
    elif ISO_DAY_RE.fullmatch(raw):
        try:
            target = date.fromisoformat(raw)
        except ValueError:
            target = today
    else:
        target = today
    note = ""
    if target == today and today not in papers and (today - timedelta(days=1)) in papers:
        target = today - timedelta(days=1)
        note = "Today’s paper isn’t published yet, so this is yesterday’s issue."
    return target, note, papers


@router.get("/paper")
def front_page_view(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    source: str = "",
    day: str = "today",
):
    """The front page (F25): Live, Briefing or the published Paper, laid out like a broadsheet."""
    from app.auth import _platform_user
    from app.services import front_boxes, front_page
    from app.services.briefing import ISO_DAY_RE, _local_today, dated_briefing_path, paper_day_for, read_paper_json
    from app.services.cover_image import lead_story
    from app.services.delivery import _latest_briefing_complete

    uid = _current_user_id(request)
    chosen = front_page.normalize_source(source)
    if chosen:
        front_page.remember_source(db, uid, chosen)
    else:
        chosen = front_page.stored_source(db, uid)
    today = _local_today()
    paper_meta: dict = {}
    notes: list[str] = []
    lead = None
    back_issues: list[dict] = []
    if chosen == "paper":
        shown, note, papers = _paper_day(day, uid, today)
        if note:
            notes.append(note)
        day_key = "today" if shown == today else shown.isoformat()
        data = read_paper_json(shown, user_id=uid)
        rows: list = []
        if data is not None:
            rows = front_page.paper_rows(db, data, user_id=uid)
            # The same lead as the X3 cover.
            picked = lead_story([{"title": row.title, "row": row} for row in rows])
            lead = picked["row"] if picked else None
            published = front_page._parse_when(data.get("published_at"))
            task = _latest_briefing_complete(db, shown, user_id=uid)
            sent = front_page._aware(task.completed_at) if task is not None and task.completed_at else None
            paper_meta = {
                "title": data.get("paper_title") or paper_naming.paper_display_title(db, shown),
                "published": published.astimezone().strftime("%H:%M") if published else "",
                "sent": sent.astimezone().strftime("%H:%M") if sent else "",
                "sent_other_day": bool(sent and sent.astimezone().date() != shown),
                "sent_date": (sent.astimezone().strftime("%d %b").lstrip("0") if sent else ""),
            }
        elif dated_briefing_path(shown, user_id=uid).exists():
            paper_meta = {"before_front_pages": True}
        else:
            paper_meta = {"missing": True}
        for issue in papers:
            back_issues.append(
                {
                    "key": "today" if issue == today else issue.isoformat(),
                    "label": "Today" if issue == today else f"{issue.strftime('%a')} {issue.day} {issue.strftime('%b')}",
                    "active": issue == shown,
                }
            )
        dateline_date = front_page.long_date(shown)
        title = paper_meta.get("title") or paper_naming.paper_display_title(db, shown)
    else:
        day_key = canonical_briefing_day(day)
        if chosen == "live":
            stories = front_page.live_stories(db, day_key, user_id=uid)[: front_page.LIVE_MAX]
        else:
            stories = front_page.briefing_source_stories(db, day_key, user_id=uid)
        rows = front_page.story_rows(db, stories, user_id=uid)
        if day_key == "all":
            first, last = front_page.retention_range(today)
            dateline_date = front_page.date_range(first, last)
            shown = today
        else:
            shown = paper_day_for(day_key) or today
            dateline_date = front_page.long_date(shown)
        title = paper_naming.paper_display_title(db, shown)
    layout = front_page.build_layout(rows, lead=lead)
    platform_user = _platform_user(request) if platform_managed_settings() else None
    boxes = front_boxes.load_boxes(db, uid, platform_user, current_labels=chosen == "paper")
    weather = next((box for box in boxes if box["key"] == "weather"), None)
    switch = []
    for key in front_page.SOURCES:
        # The day carries over; Paper has no "All", so that opens today's issue.
        target_day = "today" if key == "paper" and day_key == "all" else day_key
        query = f"?source={key}" + (f"&day={target_day}" if target_day and target_day != "today" else "")
        switch.append({"key": key, "label": front_page.SOURCE_LABELS[key], "href": f"/paper{query}", "active": key == chosen})
    here = f"/paper?source={chosen}" + (f"&day={day_key}" if day_key and day_key != "today" else "")
    return render(
        request,
        "paper.html",
        {
            **_base_context(request, db, "paper"),
            "fp_source": chosen,
            "fp_day": day_key,
            "fp_day_label": briefing_day_label(day_key) if chosen != "paper" and ISO_DAY_RE.fullmatch(day_key or "") else "",
            "fp_switch": switch,
            "fp_here": here,
            "fp_title": title,
            "fp_dateline_date": dateline_date,
            "fp_layout": layout,
            "fp_notes": notes,
            "fp_paper": paper_meta,
            "fp_back_issues": back_issues,
            "fp_boxes": boxes,
            "fp_weather": weather,
            "fp_briefing_href": briefing_path(day_key),
            "fp_settings_href": settings_path("device", "frontpage"),
            "fp_publish_at": briefing_publish_at(db),
            "briefing_article_open_enabled": article_links.briefing_article_open_enabled(db, uid),
        },
        db=db,
    )


@router.get("/search")
def search_page(request: Request, db: Annotated[Session, Depends(get_db)], q: str = "", source: str = ""):
    uid = _current_user_id(request)
    query = (q or "").strip()
    outlets = search_outlets(db, user_id=uid)
    outlet = (source or "").strip()
    if outlet not in {name for name, _count in outlets}:
        outlet = ""
    searched = bool(query or outlet)
    stories = search_stories(db, query, user_id=uid, source=outlet) if searched else []
    categories = _story_categories(db, uid)
    icons = favicon.map_for_feeds(db.query(Feed).filter(Feed.user_id == uid).all())
    icons.update(favicon.map_for_stories(stories))
    for story in stories:
        story.category = categories.get(story.source_name, "news")
        story.published_label = format_published(story.published_at or story.created_at)
        story.favicon = favicon.lookup(
            icons,
            story.source_name,
            story.canonical_url,
            favicon.host_key(story.canonical_url),
            favicon.host_key(favicon.homepage_url(story.canonical_url)),
        )
    feeds_by_name = {feed.name: feed for feed in db.query(Feed).filter(Feed.user_id == uid).all()}
    for story in stories:
        story.open_url = article_links.story_open_url(db, story, feeds_by_name)
        feed = feeds_by_name.get(story.source_name)
        story.is_summary = True if feed is None else bool(getattr(feed, "summarize", True))
        story.feed_type = (getattr(feed, "type", None) or "rss") if feed else "rss"
        story.ai_labels = card_labels(story)
    return render(
        request,
        "search.html",
        {
            **_base_context(request, db, "search"),
            "query": query,
            "outlet": outlet,
            "outlets": outlets,
            "searched": searched,
            "retention_days": env.story_retention_days,
            "stories": stories,
        },
        db=db,
    )


@router.get("/saved")
def saved_page(request: Request, db: Annotated[Session, Depends(get_db)]):
    uid = _current_user_id(request)
    items = current_saved_stories(db, user_id=uid)
    starred = current_starred_stories(db, user_id=uid)
    icons = favicon.map_for_feeds(db.query(Feed).filter(Feed.user_id == uid).all())
    icons.update(favicon.map_for_stories([*starred, *items]))
    for item in starred:
        item.published_label = format_published(item.published_at or item.created_at)
    for item in [*starred, *items]:
        item.favicon = favicon.lookup(
            icons,
            item.source_name,
            item.canonical_url,
            favicon.host_key(item.canonical_url),
            favicon.host_key(favicon.homepage_url(item.canonical_url)),
        )
        item.origin_label = saved_articles.saved_origin_label(getattr(item, "saved_origin", None))
    feeds_by_name = {feed.name: feed for feed in db.query(Feed).filter(Feed.user_id == uid).all()}
    for item in [*starred, *items]:
        item.open_url = article_links.story_open_url(db, item, feeds_by_name)
        feed = feeds_by_name.get(item.source_name)
        item.feed_type = (getattr(feed, "type", None) or "rss") if feed else "rss"
    return render(
        request,
        "saved.html",
        {
            **_base_context(request, db, "saved"),
            "items": items,
            "starred": starred,
            "keep_options": saved_articles.KEEP_OPTIONS,
        },
        db=db,
    )


@router.post("/saved")
def save_article_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    url: Annotated[str, Form()] = "",
    keep_days: Annotated[str, Form()] = "7",
    custom_date: Annotated[str, Form()] = "",
):
    try:
        story = saved_articles.save_article(
            db, url, keep_days, custom_date, origin=saved_articles.ORIGIN_MANUAL, user_id=_current_user_id(request)
        )
    except ValueError as exc:
        return _form_error(request, str(exc), "/saved")
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": f"Saved “{story.title}” for later."})
    return RedirectResponse("/saved", status_code=303)


@router.post("/saved/{story_id}/delete")
def delete_saved_article(story_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    story = _owned(db, Story, story_id, request)
    if story is None or not story.saved:
        return _form_error(request, "That saved article was not found.", "/saved", 404)
    db.delete(story)
    db.commit()
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Removed from Saved."})
    return RedirectResponse("/saved", status_code=303)



def _feeds_panel_context(request: Request, db: Session) -> dict:
    from app.services.translate import FEED_PROVIDER_CHOICES, feed_translate_mode

    uid = _current_user_id(request)
    session = session_from_request(request)
    is_admin = bool(session and session.role == "admin")
    user_row = db.get(User, uid) if uid else None
    can_add_custom = is_admin or bool(user_row and user_row.can_add_custom_sources)
    feeds = (
        db.query(Feed)
        .filter(Feed.user_id == uid)
        .order_by(Feed.enabled.desc(), Feed.name.asc())
        .all()
    )
    now = utcnow()
    from app.services.catalog import catalog_allows_scrape, catalog_rss_url, find_catalog_item

    labels = category_labels(db)
    global_interval = settings.get_int(db, "ingest_interval_minutes", env.ingest_interval_minutes)
    from app.services.ai import ai_settings

    ai = ai_settings(db)
    for feed in feeds:
        feed.is_muted = feed_is_muted(feed, now)
        feed.health = feed_health(feed, now)
        feed.health_label = feed_health_label(feed, now)
        feed.translate_mode = feed_translate_mode(feed)
        item = find_catalog_item(feed.catalog_id) if feed.catalog_id else None
        feed.has_rss_alternate = bool(item and catalog_rss_url(item))
        feed.allow_scrape = catalog_allows_scrape(item) if item else True
        if (feed.schedule_mode or "global") == "custom":
            feed.schedule_label = f"Every {settings.format_interval_short(feed.interval_minutes)}"
        else:
            feed.schedule_label = "Global schedule"
        type_label = "Scrape" if feed.type == "webpage" else ("RSS" if feed.type == "rss" else "Auto")
        article_label = "Summarise" if feed.summarize is not False else "Full article"
        cleanup = " · Strict cleanup" if (getattr(feed, "text_cleanup", None) or "standard") == "strict" else ""
        feed.meta_line = f"{type_label} · {article_label}{cleanup} · {feed.schedule_label}"
        feed.ai_summary = ai.summaries and feed.summarize is not False
        feed.ai_translate = ai.translate and feed.translate_mode == "global"
    return {
        **_base_context(request, db, "sources"),
        "sources_tab": "feeds",
        "source_next": "/sources?tab=feeds",
        "feeds": feeds,
        "feed_groups": group_feeds_by_category(feeds, labels),
        "category_labels": labels,
        "refresh_intervals": settings.REFRESH_INTERVALS,
        "global_interval": global_interval,
        "global_interval_label": settings.format_interval_short(global_interval),
        "translate_modes": FEED_PROVIDER_CHOICES,
        "text_cleanup_choices": TEXT_CLEANUP_CHOICES,
        "global_translate_provider": settings.translate_provider(db),
        "can_add_custom_sources": can_add_custom,
        "paywall_skip_enabled": article_links.paywall_skip_enabled(db),
    }


def _catalog_panel_context(request: Request, db: Session) -> dict:
    from app.services.translate import FEED_PROVIDER_CHOICES

    uid = _current_user_id(request)
    session = session_from_request(request)
    is_admin = bool(session and session.role == "admin")
    user_row = db.get(User, uid) if uid else None
    can_add_custom = is_admin or bool(user_row and user_row.can_add_custom_sources)
    return {
        **_base_context(request, db, "sources"),
        "sources_tab": "catalog",
        "source_next": "/sources?tab=catalog",
        "catalog": grouped_catalog(db, user_id=uid, approved_only=not is_admin),
        "custom_feeds": db.query(Feed)
        .filter(Feed.user_id == uid, Feed.catalog_id.is_(None))
        .order_by(Feed.name.asc())
        .all(),
        "category_labels": category_labels(db),
        "translate_modes": FEED_PROVIDER_CHOICES,
        "text_cleanup_choices": TEXT_CLEANUP_CHOICES,
        "can_add_custom_sources": can_add_custom,
        "is_admin": is_admin,
        "global_interval_label": settings.format_interval_short(
            settings.get_int(db, "ingest_interval_minutes", env.ingest_interval_minutes)
        ),
    }


def _status_panel_context(request: Request, db: Session) -> dict:
    uid = _current_user_id(request)
    session = session_from_request(request)
    username = (session.username if session else "") or settings.get_value(db, "admin_username") or "admin"
    breakdown = story_breakdown(db, user_id=uid)
    story_count = breakdown["total"]
    reader = reader_push.snapshot(db, probe=False, user_id=uid)
    delivery = delivery_status(db, user_id=uid)
    public_base = hostname.get_public_base_url(db)
    opds_path = f"/opds/u/{username}"
    opds_url = f"{public_base}{opds_path}"
    x3_path = f"/api/x3/u/{username}"
    return {
        **_base_context(request, db, "device"),
        "device_tab": "status",
        "story_count": story_count,
        "story_breakdown": breakdown,
        "briefing_min_importance": settings.briefing_min_importance(db),
        "reader": reader,
        "delivery": delivery,
        "public_base_url": public_base,
        "opds_url": opds_url,
        "opds_path": opds_path,
        "x3_news_url": f"{public_base}{x3_path}/news",
        "x3_path": x3_path,
        # Shown on demand from the catalog card (Show QR code), not as its own panel.
        "catalog_qr_svg": qrcode.svg_for(opds_url),
        "request_base_url": str(request.base_url).rstrip("/"),
        "instance_name": settings.get_value(db, "instance_name"),
        "x3_catalog_login": settings.catalog_login_enabled(db),
        "x3_catalog_username": settings.catalog_username(db),
        "x3_token_set": bool(
            user_settings_service.get_value(db, uid, "x3_sync_token")
            or settings.get_value(db, "x3_sync_token")
        ),
        "update_check": {} if platform_managed_settings() else update.last_check(db),
        "paper": paper_status(db, user_id=uid),
        "reader_device": reader_config.reader_device(db, uid),
        "health": status_health(db),
        "https_enabled": settings.https_enabled(db),
    }


def _send_panel_context(request: Request, db: Session) -> dict:
    uid = _current_user_id(request)
    reader = reader_push.snapshot(db, probe=False, user_id=uid)
    today = datetime.now().astimezone().date()
    from app.services.delivery import briefing_day_for_task, briefing_pushed_today

    paper_waiting = any(
        briefing_day_for_task(task) == today and not reader_push._is_library_task(task)
        for task in reader_push.pending_crosspoint(db, user_id=uid)
    )
    return {
        **_base_context(request, db, "device"),
        "device_tab": "send",
        "reader": reader,
        "paper": paper_status(db, user_id=uid),
        "paper_waiting": paper_waiting,
        "paper_pushed": briefing_pushed_today(db, today, user_id=uid),
    }


def _library_panel_context(request: Request, db: Session) -> dict:
    uid = _current_user_id(request)
    waiting = {
        str(Path(task.file_path)) for task in reader_push.pending_crosspoint(db, user_id=uid) if task.file_path
    }
    # Latest completed upload per file that NewsCast hasn't since removed from the reader.
    sent: dict[str, datetime] = {}
    uploads = (
        db.query(SyncTask)
        .filter(SyncTask.user_id == uid)
        .filter(SyncTask.kind == "crosspoint")
        .filter(SyncTask.status == "complete")
        .filter(SyncTask.removed_at.is_(None))
        .all()
    )
    for task in uploads:
        key = str(Path(task.file_path)) if task.file_path else ""
        if key and task.completed_at and (key not in sent or task.completed_at > sent[key]):
            sent[key] = task.completed_at
    files = _library_items(db, uid)
    for item in files:
        path = item.pop("path", "")
        item["waiting"] = path in waiting
        when = sent.get(path)
        item["sent_label"] = when.strftime("%d %b").lstrip("0") if when else ""
    return {
        **_base_context(request, db, "device"),
        "device_tab": "library",
        "library_files": files,
    }


@router.get("/sources")
def sources_page(request: Request, db: Annotated[Session, Depends(get_db)], tab: str = "feeds"):
    sources_tab = "catalog" if (tab or "").strip().lower() == "catalog" else "feeds"
    ctx = _catalog_panel_context(request, db) if sources_tab == "catalog" else _feeds_panel_context(request, db)
    return render(request, "sources.html", ctx, db=db)


@router.get("/device")
def device_page(request: Request, db: Annotated[Session, Depends(get_db)], tab: str = ""):
    can_status = _session_can_view_status(db, request)
    raw = (tab or "").strip().lower()
    if raw == "status" and can_status:
        device_tab = "status"
    elif raw in {"send", "library"}:
        device_tab = raw
    else:
        device_tab = "status" if can_status else "send"
    if device_tab == "status":
        return render(request, "device.html", _status_panel_context(request, db), db=db)
    if device_tab == "library":
        return render(request, "device.html", _library_panel_context(request, db), db=db)
    return render(request, "device.html", _send_panel_context(request, db), db=db)


@router.get("/api/activity")
def activity_status(request: Request, db: Annotated[Session, Depends(get_db)]):
    uid = _current_user_id(request)
    ingest = _ingest_for(request, db)
    reader = reader_push.snapshot(db, probe=False, user_id=uid)
    recent = reader_push.recent_sync_result(db, user_id=uid)
    return JSONResponse(
        {
            "ok": True,
            "ingest": {
                "running": bool(ingest.get("running")),
                "stoppable": bool(ingest.get("stoppable")),
                "stopping": bool(ingest.get("stopping")),
                "progress": ingest.get("progress") or "",
                "last_message": ingest.get("last_message") or "",
                "last_error": ingest.get("last_error") or "",
                "last_new_stories": int(ingest.get("last_new_stories") or 0),
                # Stories saved so far by the running refresh: the Briefing updates its list as it rises.
                "new_so_far": int(ingest.get("new_so_far") or 0),
            },
            "reader": {
                "pending": int(reader.get("pending") or 0),
                "active_label": reader.get("active_label") or "",
                "online": reader.get("online"),
                "checked": bool(reader.get("checked")),
                "sending": bool(reader.get("sending")),
                # Per-item status lines for Reader → Send → Queue (refreshed in place).
                "queue": [
                    {"task_id": item["task_id"], "state": item["state"], "status_label": item["status_label"]}
                    for item in reader.get("queue") or []
                ],
                "recent": [
                    {"task_id": item["task_id"], "state": item["state"], "status_label": item["status_label"]}
                    for item in reader.get("recent") or []
                ],
            },
            "recent_sync": recent,
        }
    )


@router.get("/feeds")
def feeds_page():
    return RedirectResponse("/sources?tab=feeds", status_code=303)


@router.get("/catalog")
def catalog_page():
    return RedirectResponse("/sources?tab=catalog", status_code=303)


@router.get("/status")
def status_page(request: Request, db: Annotated[Session, Depends(get_db)]):
    if not _session_can_view_status(db, request):
        return RedirectResponse("/device?tab=send", status_code=303)
    return RedirectResponse("/device?tab=status", status_code=303)


@router.get("/library")
def library_page():
    return RedirectResponse("/device?tab=library", status_code=303)



def _front_page_settings_context(db: Session, uid: int) -> dict:
    """Settings → General → Front page (F25), per person."""
    from app.services import front_boxes, front_page

    return {
        "front_start": front_page.start_on(db, uid),
        "front_start_choices": front_page.START_CHOICES,
        "front_boxes": front_boxes.box_settings(db, uid),
        "front_boxes_available": platform_managed_settings(),
    }


def _save_front_page_settings(db: Session, uid: int, form) -> None:
    from app.services import front_boxes

    start = str(form.get("front_start") or "").strip().lower()
    user_settings_service.set_value(db, uid, "front_start", "paper" if start == "paper" else "briefing")
    order = [part.strip() for part in str(form.get("front_boxes_order") or "").split(",") if part.strip()]
    enabled = {str(value) for value in form.getlist("front_box")}
    front_boxes.save_box_settings(db, uid, order, enabled)


def _settings_page_context(
    request: Request,
    db: Session,
    tab: str | None = "device",
    *,
    panel: str | None = None,
    hub: bool | None = None,
) -> dict:
    session = session_from_request(request)
    role = session.role if session else "user"
    platform_managed = platform_managed_settings()
    is_admin = role == "admin"
    settings_hub = bool(hub)
    if settings_hub:
        settings_tab = "device"
    else:
        settings_tab = normalize_settings_tab_for_role(tab, role, platform_managed=platform_managed)
    section_panels = settings_section_panels_for(
        settings_tab, is_admin=is_admin, platform_managed=platform_managed
    )
    settings_panel = normalize_settings_panel(
        settings_tab,
        panel,
        is_admin=is_admin,
        platform_managed=platform_managed,
    )
    # JSON-friendly map for client-side sub-chip switching across all tabs.
    panels_by_tab: dict[str, list[dict[str, object]]] = {}
    for tab_key in SETTINGS_TAB_KEYS:
        panels = settings_section_panels_for(
            tab_key, is_admin=is_admin, platform_managed=platform_managed
        )
        panels_by_tab[tab_key] = [
            {
                "id": panel_id,
                "label": label,
                "cards": list(cards),
                "icon": SETTINGS_PANEL_ICONS.get(panel_id, panel_id),
                "subtext": SETTINGS_PANEL_SUBTEXTS.get(panel_id, "Open this section"),
            }
            for panel_id, label, cards in panels
        ]
    uid = _current_user_id(request)
    base = _base_context(request, db, "settings")
    return {
        **base,
        "notifications_card_state": notifications_card_context(
            "newscast",
            base["platform_user"],
            home_url=base["stonepi_home_url"].rstrip("/"),
        ),
        "settings_hub": settings_hub,
        "settings_tab": settings_tab,
        "settings_panel": settings_panel,
        "settings_section_panels": section_panels,
        "settings_panels_by_tab": panels_by_tab,
        "settings_groups": settings_groups_for(role, platform_managed=platform_managed),
        "settings_hub_lede": SETTINGS_HUB_LEDE,
        "settings_hub_subtexts": SETTINGS_HUB_SUBTEXTS,
        "settings_tabs": settings_tabs_for(role, platform_managed=platform_managed),
        "is_admin": is_admin,
        "platform_managed": platform_managed,
        "settings_save_tabs": SETTINGS_SAVE_TABS,
        "settings_lede": SETTINGS_HUB_LEDE if settings_hub else SETTINGS_LEDES[settings_tab],
        "settings_ledes": SETTINGS_LEDES,
        "admin_username": settings.get_value(db, "admin_username"),
        **_ai_tab_context(db, base),
        "instance_name": settings.get_value(db, "instance_name"),
        "x3_token": user_settings_service.secret_hint(db, uid, "x3_sync_token"),
        "x3_catalog_login": settings.catalog_login_enabled(db),
        "x3_catalog_username": settings.catalog_username(db),
        "public_exposure": is_public_exposure(),
        "x3_device_id": settings.get_value(db, "x3_device_id"),
        "device_hostname": hostname.device_hostname(),
        "app_port": env.port,
        "refresh_intervals": settings.REFRESH_INTERVALS,
        "global_interval": settings.get_int(db, "ingest_interval_minutes", env.ingest_interval_minutes),
        "ingest_active_start": settings.get_value(db, "ingest_active_start"),
        "ingest_active_end": settings.get_value(db, "ingest_active_end"),
        "ingest_daily_at": settings.get_value(db, "ingest_daily_at"),
        "paper_prep_lead_minutes": PAPER_PREP_LEAD_MINUTES,
        "briefing_limits": settings.BRIEFING_LIMITS,
        "briefing_limit": settings.briefing_limit(db),
        "importance_min_choices": settings.IMPORTANCE_MIN_CHOICES,
        "briefing_min_importance": settings.briefing_min_importance(db),
        "briefing_category_mix": settings.briefing_category_mix_enabled(db),
        "briefing_category_opds_keys": settings.briefing_category_opds_keys(db),
        "briefing_category_shares": settings.briefing_category_shares(db),
        "briefing_publish_at": briefing_publish_at(db),
        "publication_include_saved": user_settings_service.flag_enabled(db, uid, "publication_include_saved"),
        "epub_omit_article_links": settings.epub_omit_article_links(db),
        "epub_chapters_by_source": settings.epub_chapters_by_source(db),
        "epub_x3_screen": settings.epub_x3_screen(db),
        "epub_toc_outline_numbers": settings.epub_toc_outline_numbers(db),
        "epub_contents_detail": settings.epub_contents_detail(db),
        "epub_contents_details": settings.EPUB_CONTENTS_DETAILS,
        "epub_contents_limit": settings.epub_contents_limit(db),
        "github_repo": "" if platform_managed_settings() else update.repo_from_db(db),
        "update_check": {} if platform_managed_settings() else update.last_check(db),
        "categories": list_categories(db),
        "export_categories": list_categories(db),
        "latest_backup": backup.latest_backup(),
        "keyword_include": settings.get_value(db, "keyword_include"),
        "keyword_exclude": settings.get_value(db, "keyword_exclude"),
        "translate_providers": settings.TRANSLATE_PROVIDERS,
        "translate_provider": settings.translate_provider(db),
        "translate_target_languages": translate.TARGET_LANGUAGES,
        "translate_target_lang": settings.translate_target_lang(db),
        **(
            reader_config.settings_context(db, db.get(User, uid))
            if db.get(User, uid) is not None
            else {
                "reader_device": settings.reader_device(db),
                "reader_devices": settings.READER_DEVICES,
                "reader_host": settings.get_value(db, "reader_host"),
                "reader_upload_path": settings.get_value(db, "reader_upload_path"),
                "reader_push_when_online": settings.reader_push_enabled(db),
                "reader_ssh_port": settings.reader_ssh_port(db),
                "reader_ssh_user": settings.reader_ssh_user(db),
                "reader_ssh_password": settings.secret_hint(db, "reader_ssh_password"),
                "reader_setup_nudge": False,
            }
        ),
        "reader_title_pattern": paper_naming.reader_title_pattern(db),
        "reader_category_title_pattern": paper_naming.reader_category_title_pattern(db),
        "reader_date_format": paper_naming.reader_date_format(db),
        "reader_date_formats": paper_naming.DATE_FORMATS,
        "reader_title_tokens": paper_naming.TITLE_TOKENS,
        "reader_category_title_tokens": paper_naming.CATEGORY_TITLE_TOKENS,
        "reader_date_previews": paper_naming.date_format_previews(date.today()),
        "reader_paper_label": settings.get_value(db, "reader_paper_label"),
        "reader_title_preview": paper_naming.paper_display_title(db, date.today()),
        "reader_category_title_preview": paper_naming.paper_category_display_title(db, date.today(), "Tech"),
        "delivery": delivery_status(db, user_id=uid),
        "https_enabled": settings.https_enabled(db),
        "tls_status": tls.certificate_status(db),
        "tls_download_url": f"{str(request.base_url).rstrip('/')}/settings/tls/root-ca.pem",
        "https_share_url": hostname.get_share_url(db) if settings.https_enabled(db) else "",
        "tls_pending_restart": settings.https_enabled(db) and request.url.scheme != "https",
        "ui_lang": settings.resolve_ui_lang(db, user_id=uid),
        "ui_lang_choices": settings.UI_LANG_CHOICES,
        "paywall_skip_enabled": article_links.paywall_skip_enabled(db),
        "article_link_label": article_links.article_link_label(db, uid),
        "article_link_label_default": article_links.DEFAULT_ARTICLE_LINK_LABEL,
        "briefing_article_open_enabled": article_links.briefing_article_open_enabled(db, uid),
        "briefing_article_open_button": article_links.briefing_article_open_button(db, uid),
        **_front_page_settings_context(db, uid),
        "household_users": users_service.list_users(db),
        "login_qr_user": None,
        "login_qr_svg": None,
        "login_qr_url": None,
        "users_notice": None,
        "approved_catalog_ids": catalog_service.approved_catalog_ids(db),
        "catalog_for_approval": catalog_with_status(db, user_id=uid, approved_only=False),
    }


@router.get("/settings")
def settings_page(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    tab: str | None = None,
    panel: str | None = None,
):
    raw = (tab or "").strip()
    hub = raw == "" or raw.lower() == "hub"
    return render(
        request,
        "settings.html",
        _settings_page_context(request, db, None if hub else raw, panel=panel, hub=hub),
        db=db,
    )


@router.post("/library")
def upload_library_file(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    title: Annotated[str, Form()] = "",
    queue_for_reader: Annotated[str, Form()] = "",
    file: UploadFile = File(...),
):
    data = file.file.read(library.MAX_UPLOAD_BYTES + 1)
    queue = str(queue_for_reader or "").strip().lower() in {"1", "on", "true", "yes"}
    try:
        library.add_library_file(
            db,
            file.filename or "document",
            data,
            title,
            user_id=_current_user_id(request),
            queue_for_reader=queue,
        )
    except ValueError as exc:
        return _form_error(request, str(exc), "/library")
    message = "Added to Library (OPDS). Not sent to the reader."
    if queue:
        result = reader_push.flush_pending(db, user_id=_current_user_id(request))
        if not result.get("online"):
            message = "Added to Library. It will send when the reader is on Wi-Fi."
        elif result.get("uploaded"):
            message = "Added to Library and sent to the reader."
        else:
            message = "Added to Library. It is waiting in Send."
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": message})
    return RedirectResponse("/device?tab=library", status_code=303)


def _send_queued_now(db: Session, uid: int, task: SyncTask, what: str) -> str:
    """After queuing ``task``, try to upload straight away and say what happened to it.

    "Send to reader" means send now: if the reader is asleep the item simply waits in
    the queue and goes out on the next push. Push now remains for "everything waiting".
    """
    result = reader_push.flush_pending(db, user_id=uid)
    if not result.get("online"):
        return f"{what} is queued. It will send when the reader is on Wi-Fi."
    db.refresh(task)
    if task.status == "complete":
        if result.get("skipped") and not result.get("uploaded"):
            return f"{what} is already on the reader."
        return f"{what} sent to the reader."
    if task.status == "failed":
        return f"Couldn’t send {what[0].lower() + what[1:]}: {task.error_message or 'unknown error'}"
    if task.error_message and (task.attempts or 0) > 0:
        return f"Couldn’t send {what[0].lower() + what[1:]}: {task.error_message.rstrip('.')}. NewsCast will try again."
    return f"{what} is queued."


@router.post("/library/{file_id}/push")
def push_library_file(file_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    item = _owned(db, LibraryFile, file_id, request)
    if item is None:
        return _form_error(request, "File not found.", "/library", status_code=404)
    try:
        task = library.enqueue_library_file(db, item)
    except FileNotFoundError as exc:
        return _form_error(request, str(exc), "/library")
    message = _send_queued_now(db, _current_user_id(request), task, item.title or "File")
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": message})
    return RedirectResponse("/device?tab=library", status_code=303)


@router.post("/reader/poll")
def poll_reader(request: Request, db: Annotated[Session, Depends(get_db)], next: Annotated[str, Form()] = "/library"):
    nxt = _reader_redirect_next(db, request, next)
    uid = _current_user_id(request)
    host = reader_push.reader_host(db, user_id=uid)
    online = reader_push.reader_reachable(host, db=db, user_id=uid)
    reader_push.remember_probe(host, online)
    message = f"{host} is {'online' if online else 'asleep'}."
    # Push when online is on: a reader that answers gets its queue straight away.
    if online and reader_config.reader_push_enabled(db, uid) and reader_push.pending_crosspoint(db, user_id=uid):
        result = reader_push.flush_pending(db, user_id=uid)
        sent = int(result.get("uploaded") or 0) + int(result.get("skipped") or 0)
        if sent:
            message += f" Sent {sent} file{'s' if sent != 1 else ''} from the queue."
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": message, "online": online, "host": host})
    return RedirectResponse(nxt, status_code=303)


@router.post("/reader/push")
def push_reader_now(request: Request, db: Annotated[Session, Depends(get_db)], next: Annotated[str, Form()] = "/status"):
    nxt = _reader_redirect_next(db, request, next)
    uid = _current_user_id(request)
    # Flush only what is already queued — do not sneak in today's paper or re-queue every library file.
    pending_before = len(reader_push.pending_crosspoint(db, user_id=uid))
    result = reader_push.flush_pending(db, user_id=uid)
    if result.get("busy"):
        message = "A push to the reader is already running. Anything still waiting goes on the next try."
    elif result.get("online"):
        message = f"Pushed {result.get('uploaded', 0)} file{'s' if result.get('uploaded') != 1 else ''} to the reader."
        if pending_before == 0 and result.get("uploaded", 0) == 0:
            message = "Nothing waiting to push. Queue a file or publish today's paper first."
        failed = (
            db.query(SyncTask)
            .filter(SyncTask.user_id == uid)
            .filter(SyncTask.status == "failed")
            .order_by(SyncTask.completed_at.desc())
            .first()
        )
        if result.get("uploaded", 0) == 0 and result.get("errors"):
            message = f"Couldn’t send: {result['errors'][0]}"
        elif result.get("uploaded", 0) == 0 and failed and failed.error_message:
            message = f"Couldn’t send: {failed.error_message}"
    else:
        message = "Reader is asleep. Files are queued until it is on Wi-Fi."
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": message, **result})
    return RedirectResponse(nxt, status_code=303)


@router.post("/reader/queue")
def queue_reader_later(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    next: Annotated[str, Form()] = "/status",
    include_paper: Annotated[str, Form()] = "",
    include_library: Annotated[str, Form()] = "1",
):
    nxt = _reader_redirect_next(db, request, next)
    uid = _current_user_id(request)
    truthy = {"1", "on", "true", "yes"}
    want_paper = str(include_paper or "").strip().lower() in truthy
    want_library = str(include_library or "").strip().lower() in truthy
    # Send → Today's paper posts include_paper=1, include_library=0 (the paper alone).
    tasks = reader_push.enqueue_briefing_and_library(
        db,
        user_id=uid,
        include_briefing=want_paper,
        include_library=want_library,
    )
    published = paper_status(db, user_id=uid)["published"]
    if want_paper and not want_library:
        # Send → Today's paper → Send to reader: queue it, then send straight away.
        message = (
            _send_queued_now(db, uid, tasks[0], "Today’s paper")
            if tasks
            else "Today's paper isn't ready to send yet. Generate it first."
        )
    else:
        message = f"Queued {len(tasks)} file{'s' if len(tasks) != 1 else ''} for when the reader is on Wi-Fi."
        if want_paper and not published:
            message += " Today's paper is not published yet — library files were still queued."
    if _wants_json(request):
        return JSONResponse(
            {"ok": True, "message": message, "pending": len(reader_push.pending_crosspoint(db, user_id=uid))}
        )
    return RedirectResponse(nxt, status_code=303)


@router.post("/reader/queue/{task_id}/cancel")
def cancel_reader_queue(
    task_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    next: Annotated[str, Form()] = "/status",
):
    nxt = _reader_redirect_next(db, request, next)
    if not reader_push.cancel_pending(db, task_id, user_id=_current_user_id(request)):
        return _form_error(request, "That queued file was already gone.", nxt)
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Removed from the queue."})
    return RedirectResponse(nxt, status_code=303)


@router.post("/reader/publish")
def publish_reader_paper(request: Request, db: Annotated[Session, Depends(get_db)], next: Annotated[str, Form()] = "/status"):
    nxt = _reader_redirect_next(db, request, next)
    uid = _current_user_id(request)
    from app.services.briefing import current_stories

    publish_daily_briefing(db, overwrite=True, user_id=uid)
    story_count = len(list(current_stories(db, day="today", user_id=uid)))
    queued = None
    if story_count and reader_config.reader_push_enabled(db, uid):
        queued = reader_push.enqueue_frozen_briefing(db, user_id=uid)
    if story_count == 0:
        message = "Generated an empty paper — no stories in today’s briefing yet. Nothing was queued for the reader."
    elif queued is not None:
        message = f"Generated today’s paper ({story_count} stories) and queued it for the reader."
    else:
        message = f"Generated today’s paper ({story_count} stories)."
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": message, "stories": story_count})
    return RedirectResponse(nxt, status_code=303)


@router.post("/library/{file_id}/delete")
def delete_library_file_form(file_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    item = _owned(db, LibraryFile, file_id, request)
    if item is None:
        return _form_error(request, "File not found.", "/library", status_code=404)
    library.delete_library_file(db, item)
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Removed from the library."})
    return RedirectResponse("/device?tab=library", status_code=303)


@router.post("/ingest")
def ingest_form(request: Request):
    # manual=True: the only kind of refresh the top-bar Stop button can halt.
    uid = _current_user_id(request)
    if _is_admin(request):
        result = start_ingest(force=True, manual=True, started_by=uid)
    else:
        # Members refresh their own sources only; the whole household is admin work.
        result = start_ingest(force=True, manual=True, user_id=uid, started_by=uid)
    if _wants_json(request):
        return JSONResponse(result)
    return RedirectResponse("/", status_code=303)


@router.post("/ingest/stop")
def ingest_stop_form(request: Request):
    result = request_stop(_current_user_id(request), is_admin=_is_admin(request))
    if _wants_json(request):
        return JSONResponse(result)
    return RedirectResponse("/", status_code=303)


@router.post("/feeds")
def create_feed_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    name: Annotated[str, Form()],
    url: Annotated[str, Form()] = "",
    homepage_url: Annotated[str, Form()] = "",
    rss_url: Annotated[str, Form()] = "",
    category: Annotated[str, Form()] = "news",
    source_type: Annotated[str, Form()] = "auto",
    summarize: Annotated[str, Form()] = "1",
    translate: Annotated[str, Form()] = "off",
    next: Annotated[str, Form()] = "/sources?tab=feeds",
):
    nxt = safe_next(next)
    if nxt not in SOURCES_NEXT:
        nxt = "/sources?tab=feeds"
    nxt = _normalize_sources_next(nxt)
    from app.services import feed_urls
    from app.services.translate import parse_feed_translate_mode

    kind = feed_urls.normalize_feed_type(source_type, default="auto")
    home = feed_urls.clean_http_url(homepage_url)
    rss = feed_urls.clean_http_url(rss_url)
    legacy = feed_urls.clean_http_url(url)
    # Legacy single-url form: map into the matching side for the chosen type.
    if legacy and not home and not rss:
        if kind == "rss":
            rss = legacy
        else:
            home = legacy
    err = feed_urls.required_url_for_type(kind, home, rss)
    if err:
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": err}, status_code=400)
        return _form_error(request, err, nxt, 400)

    do_translate, translate_provider = parse_feed_translate_mode(translate)
    uid = _current_user_id(request)
    if not may_add_custom_sources(db, session_from_request(request)):
        msg = "Custom sources are not enabled for your account."
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": msg}, status_code=403)
        return _form_error(request, msg, nxt, 403)
    active = feed_urls.active_url_for(kind, home, rss)
    existing = db.query(Feed).filter(Feed.user_id == uid, Feed.url == active).one_or_none()
    if existing is None:
        feed = Feed(
            user_id=uid,
            name=name.strip() or (urlparse(active).netloc or "Source"),
            url=active,
            homepage_url=home or None,
            rss_url=rss or None,
            category=category,
            type=kind,
            enabled=True,
            summarize=summarize != "0",
            translate=do_translate,
            translate_provider=translate_provider,
        )
        feed_urls.sync_feed_urls(feed)
        db.add(feed)
        db.commit()
        added = db.query(Feed).filter(Feed.user_id == uid, Feed.url == feed.url).one_or_none()
        if added:
            favicon.capture_for_feed_async(added.id)
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Source added."})
    return RedirectResponse(nxt, status_code=303)


@router.post("/feeds/{feed_id}/schedule")
def save_feed_schedule(
    feed_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    schedule_mode: Annotated[str, Form()] = "global",
    interval_minutes: Annotated[str, Form()] = "",
    summarize: Annotated[str, Form()] = "1",
    translate: Annotated[str, Form()] = "off",
    keyword_include: Annotated[str, Form()] = "",
    keyword_exclude: Annotated[str, Form()] = "",
    paywall_skip: Annotated[str, Form()] = "",
    feed_type: Annotated[str, Form()] = "",
    homepage_url: Annotated[str, Form()] = "",
    rss_url: Annotated[str, Form()] = "",
    text_cleanup: Annotated[str | None, Form()] = None,
    category: Annotated[str | None, Form()] = None,
):
    feed = _owned(db, Feed, feed_id, request)
    if feed is None:
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": "Feed not found."}, status_code=404)
        return RedirectResponse("/sources?tab=feeds", status_code=303)
    from app.services import feed_urls
    from app.services.catalog import (
        SOURCE_LABELS,
        apply_catalog_type,
        catalog_allows_scrape,
        find_catalog_item,
    )
    from app.services.translate import parse_feed_translate_mode

    wanted_type = (feed_type or feed.type or "rss").strip().lower()
    if wanted_type not in SOURCE_LABELS:
        wanted_type = (feed.type or "rss").strip().lower()

    item = find_catalog_item(feed.catalog_id) if feed.catalog_id else None
    if wanted_type in {"webpage", "auto"} and item is not None and not catalog_allows_scrape(item):
        msg = "This catalog source is RSS-only."
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": msg}, status_code=400)
        return _form_error(request, msg, "/sources?tab=feeds", 400)

    home = feed_urls.clean_http_url(homepage_url)
    rss = feed_urls.clean_http_url(rss_url)
    from app.routers.feeds import repoints_feed

    # Pointing a source (e.g. a catalog one) at a new URL is adding a custom source.
    if repoints_feed(feed, home, rss) and not may_add_custom_sources(db, session_from_request(request)):
        msg = "Custom sources are not enabled for your account."
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": msg}, status_code=403)
        return _form_error(request, msg, "/sources?tab=feeds", 403)
    err = feed_urls.required_url_for_type(wanted_type, home, rss)
    if err and feed.catalog_id:
        if item is not None:
            # Keep user-submitted sides; catalog fills any still-missing alternate.
            feed.homepage_url = home or None
            feed.rss_url = rss or None
            try:
                apply_catalog_type(feed, item, wanted_type)
                err = None
            except ValueError as exc:
                err = str(exc)
        else:
            feed.type = wanted_type
    elif not err:
        feed.homepage_url = home or None
        feed.rss_url = rss or None
        feed.type = wanted_type
        try:
            feed_urls.sync_feed_urls(feed)
        except ValueError as exc:
            err = str(exc)
    if err:
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": err}, status_code=400)
        return _form_error(request, err, "/sources?tab=feeds", 400)

    clash = (
        db.query(Feed)
        .filter(Feed.user_id == feed.user_id, Feed.url == feed.url, Feed.id != feed.id)
        .one_or_none()
    )
    if clash is not None:
        msg = "Another source already uses that active URL."
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": msg}, status_code=409)
        return _form_error(request, msg, "/sources?tab=feeds", 409)

    feed.schedule_mode = schedule_mode if schedule_mode in {"global", "custom"} else "global"
    if feed.schedule_mode == "custom":
        try:
            minutes = int(interval_minutes)
            feed.interval_minutes = minutes if minutes > 0 else 60
        except ValueError:
            feed.interval_minutes = 60
    feed.summarize = summarize != "0"
    do_translate, translate_provider = parse_feed_translate_mode(translate)
    feed.translate = do_translate
    feed.translate_provider = translate_provider
    feed.paywall_skip = bool(paywall_skip) and article_links.paywall_skip_enabled(db)
    feed.keyword_include = keyword_include.strip()
    feed.keyword_exclude = keyword_exclude.strip()
    if text_cleanup is not None:
        feed.text_cleanup = normalize_text_cleanup(text_cleanup)
    if category is not None and category.strip() in category_labels(db):
        feed.category = category.strip()
    db.commit()
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Source settings saved."})
    return RedirectResponse("/sources?tab=feeds", status_code=303)


@router.post("/feeds/{feed_id}/mute")
def mute_feed(feed_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    feed = _owned(db, Feed, feed_id, request)
    if feed is None:
        return _form_error(request, "Feed not found.", "/feeds", 404)
    feed.muted_until = utcnow() + timedelta(hours=24)
    db.commit()
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": f"Muted {feed.name} for 24 hours."})
    return RedirectResponse("/sources?tab=feeds", status_code=303)


@router.post("/feeds/{feed_id}/unmute")
def unmute_feed(feed_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    feed = _owned(db, Feed, feed_id, request)
    if feed is None:
        return _form_error(request, "Feed not found.", "/feeds", 404)
    feed.muted_until = None
    db.commit()
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": f"Unmuted {feed.name}."})
    return RedirectResponse("/sources?tab=feeds", status_code=303)


@router.post("/feeds/{feed_id}/refresh")
def refresh_one_feed(feed_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    feed = _owned(db, Feed, feed_id, request)
    if feed is None:
        if _wants_json(request):
            return JSONResponse({"ok": False, "message": "Feed not found."}, status_code=404)
        return RedirectResponse("/sources?tab=feeds", status_code=303)
    result = start_ingest(force=True, feed_id=feed_id)
    if _wants_json(request):
        return JSONResponse(result, status_code=200 if result.get("ok") else 400)
    return RedirectResponse("/sources?tab=feeds", status_code=303)


@router.post("/feeds/{feed_id}/toggle")
def toggle_feed(feed_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    feed = _owned(db, Feed, feed_id, request)
    if feed is None:
        return _form_error(request, "Feed not found.", "/sources?tab=feeds", 404)
    feed.enabled = not feed.enabled
    db.commit()
    if feed.enabled and not favicon.cached_src(feed.favicon_name):
        favicon.capture_for_feed_async(feed.id)
    if _wants_json(request):
        return JSONResponse({"ok": True, "enabled": bool(feed.enabled)})
    return RedirectResponse("/sources?tab=feeds", status_code=303)


@router.post("/feeds/{feed_id}/delete")
def delete_feed_form(
    feed_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    next: Annotated[str, Form()] = "/sources?tab=feeds",
):
    feed = _owned(db, Feed, feed_id, request)
    if feed is None:
        return _form_error(request, "Feed not found.", "/sources?tab=feeds", 404)
    db.delete(feed)
    db.commit()
    nxt = next if next in SOURCES_NEXT else "/sources?tab=feeds"
    nxt = _normalize_sources_next(nxt)
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Removed the feed."})
    return RedirectResponse(nxt, status_code=303)


@router.post("/catalog/{catalog_id}/add")
def add_catalog_form(catalog_id: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    from app.routers.feeds import add_catalog_feed

    session = session_from_request(request)
    is_admin = bool(session and session.role == "admin")
    if not is_admin and not catalog_service.is_catalog_approved(db, catalog_id):
        return _form_error(request, "That source is not approved for this household.", "/catalog", 403)
    add_catalog_feed(db, catalog_id, user_id=_current_user_id(request))
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Feed enabled."})
    return RedirectResponse("/sources?tab=catalog", status_code=303)


@router.post("/catalog/{catalog_id}/remove")
def remove_catalog_form(catalog_id: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    from app.services.catalog import find_catalog_item

    uid = _current_user_id(request)
    item = find_catalog_item(catalog_id)
    query = db.query(Feed).filter(Feed.user_id == uid)
    if item:
        query = query.filter((Feed.catalog_id == catalog_id) | (Feed.url == item["url"]))
    else:
        query = query.filter(Feed.catalog_id == catalog_id)
    feeds = query.all()  # catalog id and legacy URL can both match
    for feed in feeds:
        db.delete(feed)
    if feeds:
        db.commit()
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Removed the feed."})
    return RedirectResponse("/sources?tab=catalog", status_code=303)


@router.post("/settings")
async def save_settings(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin_username: Annotated[str, Form()] = "",
    current_password: Annotated[str, Form()] = "",
    new_password: Annotated[str, Form()] = "",
    new_password_confirm: Annotated[str, Form()] = "",
    instance_name: Annotated[str, Form()] = "",
    x3_sync_token: Annotated[str, Form()] = "",
    clear_x3_sync_token: Annotated[str, Form()] = "",
    x3_catalog_login: Annotated[str, Form()] = "",
    x3_catalog_username: Annotated[str, Form()] = "",
    x3_device_id: Annotated[str, Form()] = "",
    ingest_interval_minutes: Annotated[str, Form()] = "",
    ingest_active_start: Annotated[str, Form()] = "",
    ingest_active_end: Annotated[str, Form()] = "",
    ingest_daily_at: Annotated[str, Form()] = "",
    briefing_limit: Annotated[str, Form()] = "",
    briefing_min_importance: Annotated[str, Form()] = "",
    briefing_category_mix: Annotated[str, Form()] = "",
    briefing_publish_at: Annotated[str, Form()] = "",
    publication_include_saved: Annotated[str, Form()] = "",
    epub_omit_article_links: Annotated[str, Form()] = "",
    epub_chapters_by_source: Annotated[str, Form()] = "",
    epub_x3_screen: Annotated[str, Form()] = "",
    epub_toc_outline_numbers: Annotated[str, Form()] = "",
    epub_contents_detail: Annotated[str, Form()] = "",
    epub_contents_limit: Annotated[str, Form()] = "",
    github_repo: Annotated[str, Form()] = "",
    keyword_include: Annotated[str, Form()] = "",
    keyword_exclude: Annotated[str, Form()] = "",
    translate_provider: Annotated[str, Form()] = "google",
    translate_target_lang: Annotated[str, Form()] = "en",
    reader_host: Annotated[str, Form()] = "",
    reader_upload_path: Annotated[str, Form()] = "",
    reader_push_when_online: Annotated[str, Form()] = "",
    reader_device: Annotated[str, Form()] = "xteink",
    reader_ssh_port: Annotated[str, Form()] = "",
    reader_ssh_user: Annotated[str, Form()] = "",
    reader_ssh_password: Annotated[str, Form()] = "",
    clear_reader_ssh_password: Annotated[str, Form()] = "",
    reader_firmware: Annotated[str | None, Form()] = None,
    reader_keep_days: Annotated[str | None, Form()] = None,
    reader_push_window: Annotated[str | None, Form()] = None,
    reader_push_scan: Annotated[str | None, Form()] = None,
    reader_push_trigger: Annotated[str | None, Form()] = None,
    reader_title_pattern: Annotated[str, Form()] = "",
    reader_category_title_pattern: Annotated[str, Form()] = "",
    reader_date_format: Annotated[str, Form()] = "iso",
    reader_paper_label: Annotated[str, Form()] = "",
    settings_tab: Annotated[str, Form()] = "device",
):
    session = session_from_request(request)
    role = session.role if session else "user"
    is_admin = role == "admin"
    platform_managed = platform_managed_settings()
    tab = normalize_settings_tab_for_role(settings_tab, role, platform_managed=platform_managed)
    if tab in ADMIN_ONLY_SETTINGS_TABS and not is_admin:
        return _settings_error(request, "That settings section is for the household admin.", "device")
    if tab in PLATFORM_HIDDEN_SETTINGS_TABS and platform_managed:
        return _settings_error(request, PLATFORM_MANAGED_MESSAGE, "device")
    form = await request.form()
    reauth = False
    current_user, current_pass = settings.get_admin_credentials(db)
    changing_password = bool(new_password.strip()) and not platform_managed
    changing_username = (
        bool(admin_username.strip()) and admin_username.strip() != current_user and not platform_managed
    )

    if (changing_password or changing_username) and not is_admin:
        return _settings_error(request, "Only the household admin can change login credentials here.", tab)

    if changing_password or changing_username:
        if not passwords.verify_password(current_pass, current_password):
            return _settings_error(request, "Current password is incorrect.", tab)
        if changing_password:
            if new_password != new_password_confirm:
                return _settings_error(request, "New passwords do not match.", tab)
            if len(new_password) < 4:
                return _settings_error(request, "New password must be at least 4 characters.", tab)
            hashed = passwords.hash_password(new_password)
            settings.set_value(db, "admin_password", hashed)
            admin_row = db.query(User).filter(User.username == current_user).one_or_none()
            if admin_row is not None:
                admin_row.password = hashed
                db.commit()
            reauth = True
        if changing_username:
            settings.set_value(db, "admin_username", admin_username.strip())
            admin_row = db.query(User).filter(User.username == current_user).one_or_none()
            if admin_row is not None:
                admin_row.username = admin_username.strip()
                db.commit()
            reauth = True

    # One form carries every panel, but only the submitted tab's keys are written:
    # a save from one tab must never reset (or blank) another tab's values. Keys
    # read household-wide (briefing, ingest, EPUB) are written by admins only.
    turning_https_on = False
    turning_https_off = False
    if is_admin and not platform_managed and tab == "device":
        previous_https = settings.https_enabled(db)
        want_https = bool(str(form.get("https_enabled") or "").strip())
        turning_https_on = want_https and not previous_https
        turning_https_off = previous_https and not want_https
        if want_https:
            try:
                tls.ensure_certificate(db)
            except Exception:
                logger.exception("TLS certificate generation failed")
                return _settings_error(
                    request,
                    "Could not create the local HTTPS certificate. Check disk space and try again.",
                    tab,
                )
        settings.set_value(db, "https_enabled", "1" if want_https else "0")
    if tab == "device" and session and session.user_id:
        if "ui_lang" in form:
            ui_lang = str(form.get("ui_lang") or settings.DEFAULT_UI_LANG).strip().lower()
            allowed_langs = {code for code, _label in settings.UI_LANG_CHOICES}
            if ui_lang not in allowed_langs:
                ui_lang = settings.DEFAULT_UI_LANG
            if is_admin:
                settings.set_value(db, "ui_lang", ui_lang)
            user_settings_service.set_value(db, session.user_id, "ui_lang", ui_lang)
            own_row = db.get(User, session.user_id)
            if own_row is not None:
                own_row.ui_lang = ui_lang
                db.commit()
        if "article_link_label" in form:
            user_settings_service.set_value(
                db,
                session.user_id,
                "article_link_label",
                article_links.normalize_article_link_label(str(form.get("article_link_label") or "")),
            )
        if form.get("front_page_form"):
            _save_front_page_settings(db, session.user_id, form)
        # Briefing View options — default-on flags; unchecked checkboxes omit the key.
        user_settings_service.set_value(
            db,
            session.user_id,
            "briefing_article_open_enabled",
            "1" if str(form.get("briefing_article_open_enabled") or "").strip() else "0",
        )
        user_settings_service.set_value(
            db,
            session.user_id,
            "briefing_article_open_button",
            "1" if str(form.get("briefing_article_open_button") or "").strip() else "0",
        )

    if is_admin and tab == "device":
        settings.set_value(db, "paywall_skip_enabled", "1" if str(form.get("paywall_skip_enabled") or "").strip() else "0")
        if "instance_name" in form:
            if instance_name.strip():
                settings.set_value(db, "instance_name", instance_name.strip()[:80])
            else:
                settings.clear_value(db, "instance_name")

    if is_admin and tab == "llm":
        from app.services.ai import ai_settings, platform_available

        before = ai_settings(db)
        if platform_available():
            settings.set_value(db, "ai_enabled", "1" if str(form.get("ai_enabled") or "").strip() else "0")
        if "ai_summaries" in form:
            settings.set_value(db, "ai_summaries", "ai" if form.get("ai_summaries") == "ai" else "device")
        if "ai_importance" in form:
            settings.set_value(db, "ai_importance", "ai" if form.get("ai_importance") == "ai" else "rules")
        provider = translate_provider.strip().lower()
        if "translate_provider" in form and provider in settings.TRANSLATE_PROVIDER_IDS:
            settings.set_value(db, "translate_provider", provider)
        after = ai_settings(db)
        if (after.summaries and not before.summaries) or (after.importance and not before.importance):
            # AI just switched on for a task: redo stories that used the non-AI path (catchup.py).
            from app.services.catchup import start_catchup

            start_catchup()

    if is_admin and tab == "filters":
        if "keyword_include" in form:
            settings.set_value(db, "keyword_include", keyword_include.strip())
        if "keyword_exclude" in form:
            settings.set_value(db, "keyword_exclude", keyword_exclude.strip())
    if is_admin and tab == "translation":
        if "translate_target_lang" in form:
            settings.set_value(db, "translate_target_lang", translate.normalize_target_lang(translate_target_lang))
    uid = _current_user_id(request)
    if tab == "reader":
        user_row = db.get(User, uid)
        if user_row is not None:
            try:
                reader_config.save_reader_settings(
                    db,
                    user_row,
                    reader_device_value=reader_device,
                    reader_host_value=reader_host,
                    reader_upload_path_value=reader_upload_path,
                    reader_push_when_online=bool(reader_push_when_online),
                    reader_ssh_port_value=reader_ssh_port,
                    reader_ssh_user_value=reader_ssh_user,
                    reader_ssh_password_value=reader_ssh_password,
                    clear_reader_ssh_password=bool(clear_reader_ssh_password),
                    reader_firmware_value=reader_firmware,
                    reader_keep_days_value=reader_keep_days,
                    reader_push_window_value=reader_push_window,
                    reader_push_scan_value=reader_push_scan,
                    reader_push_trigger_value=reader_push_trigger,
                )
            except ValueError as exc:
                return _settings_error(request, str(exc), tab)
        if is_admin:
            settings.set_value(db, "x3_catalog_login", "1" if x3_catalog_login else "0")
            if "x3_catalog_username" in form:
                if x3_catalog_username.strip():
                    settings.set_value(db, "x3_catalog_username", x3_catalog_username.strip()[:80])
                else:
                    settings.clear_value(db, "x3_catalog_username")
            if "x3_device_id" in form:
                settings.set_value(db, "x3_device_id", x3_device_id.strip())
    if is_admin and tab == "publication":
        if "reader_title_pattern" in form:
            settings.set_value(db, "reader_title_pattern", paper_naming.normalize_title_pattern(reader_title_pattern))
        if "reader_category_title_pattern" in form:
            settings.set_value(
                db,
                "reader_category_title_pattern",
                paper_naming.normalize_category_title_pattern(reader_category_title_pattern),
            )
        if "reader_date_format" in form:
            settings.set_value(db, "reader_date_format", paper_naming.normalize_date_format(reader_date_format))
        if "reader_paper_label" in form:
            label = paper_naming.normalize_paper_label(reader_paper_label)
            if label:
                settings.set_value(db, "reader_paper_label", label)
            else:
                settings.clear_value(db, "reader_paper_label")

    if clear_x3_sync_token:
        user_settings_service.clear_value(db, uid, "x3_sync_token")
        if is_admin:
            settings.clear_value(db, "x3_sync_token")
    elif x3_sync_token.strip():
        user_settings_service.set_value(db, uid, "x3_sync_token", x3_sync_token.strip())
        if is_admin:
            settings.set_value(db, "x3_sync_token", x3_sync_token.strip())

    if is_admin and tab == "schedule":
        if ingest_interval_minutes.strip():
            try:
                minutes = int(ingest_interval_minutes)
                if minutes > 0:
                    settings.set_value(db, "ingest_interval_minutes", str(minutes))
            except ValueError:
                return _settings_error(request, "Refresh interval must be a number of minutes.", tab)
        if "ingest_active_start" in form or "ingest_active_end" in form:
            start_clock = normalize_optional_clock(ingest_active_start)
            end_clock = normalize_optional_clock(ingest_active_end)
            if start_clock:
                settings.set_value(db, "ingest_active_start", start_clock)
            else:
                settings.clear_value(db, "ingest_active_start")
            if end_clock:
                settings.set_value(db, "ingest_active_end", end_clock)
            else:
                settings.clear_value(db, "ingest_active_end")
        if "ingest_daily_at" in form:
            daily_clock = normalize_optional_clock(ingest_daily_at)
            if daily_clock:
                settings.set_value(db, "ingest_daily_at", daily_clock)
            else:
                settings.clear_value(db, "ingest_daily_at")
        if briefing_publish_at.strip():
            settings.set_value(db, "briefing_publish_at", normalize_publish_at(briefing_publish_at))
    if tab == "publication":
        # Per-account: the only Publication setting a member owns.
        user_settings_service.set_value(
            db,
            uid,
            "publication_include_saved",
            "1" if str(publication_include_saved or "").strip() else "0",
        )
    if is_admin and tab == "publication":
        if briefing_limit.strip():
            try:
                limit = int(briefing_limit)
            except ValueError:
                return _settings_error(request, "Briefing size must be a number of stories.", tab)
            if limit not in settings.BRIEFING_LIMIT_VALUES:
                return _settings_error(request, "Choose 10, 20, 30, 40, or 50 stories.", tab)
            settings.set_value(db, "briefing_limit", str(limit))
        if briefing_min_importance.strip():
            try:
                minimum = int(briefing_min_importance)
            except ValueError:
                return _settings_error(request, "Paper importance must be a number from 1 to 5.", tab)
            if minimum not in settings.IMPORTANCE_MIN_VALUES:
                return _settings_error(request, "Choose a paper importance threshold from 1 to 5.", tab)
            settings.set_value(db, "briefing_min_importance", str(minimum))
        settings.set_value(db, "briefing_category_mix", "1" if briefing_category_mix else "0")
        category_shares: dict[str, int] = {}
        opds_keys: set[str] = set()
        for category in list_categories(db):
            raw = str(form.get(f"category_share_{category.key}", "") or "").strip()
            if raw == "":
                continue
            try:
                percent = int(raw)
            except ValueError:
                return _settings_error(request, f"Category share for {category.label} must be a whole number.", tab)
            if percent < 0 or percent > 100:
                return _settings_error(request, "Category shares must be between 0 and 100.", tab)
            category_shares[category.key] = percent
        explicit_total = sum(value for value in category_shares.values() if value > 0)
        if explicit_total > 100:
            return _settings_error(request, "Category percentages cannot add up to more than 100.", tab)
        settings.set_value(db, "briefing_category_shares", settings.encode_category_shares(category_shares))
        for category in list_categories(db):
            if form.get(f"category_opds_{category.key}"):
                opds_keys.add(category.key)
        settings.set_value(db, "briefing_category_opds_keys", settings.encode_category_opds_keys(opds_keys))
        settings.set_value(
            db,
            "epub_omit_article_links",
            "1" if str(epub_omit_article_links or "").strip() else "0",
        )
        settings.set_value(
            db,
            "epub_chapters_by_source",
            "1" if str(epub_chapters_by_source or "").strip() else "0",
        )
        settings.set_value(
            db,
            "epub_x3_screen",
            "1" if str(epub_x3_screen or "").strip() else "0",
        )
        settings.set_value(
            db,
            "epub_toc_outline_numbers",
            "1" if str(epub_toc_outline_numbers or "").strip() else "0",
        )
        if epub_contents_detail.strip():
            settings.set_value(
                db, "epub_contents_detail", settings.normalize_epub_contents_detail(epub_contents_detail)
            )
        if epub_contents_limit.strip():
            settings.set_value(
                db, "epub_contents_limit", str(settings.normalize_epub_contents_limit(epub_contents_limit))
            )
    if is_admin and tab == "update" and not platform_managed_settings():
        repo = update.normalize_repo(github_repo)
        if github_repo.strip() and not repo:
            return _settings_error(request, "GitHub repository must look like owner/NewsCast.", tab)
        if repo:
            settings.set_value(db, "github_repo", repo)
        else:
            settings.clear_value(db, "github_repo")

    message = "Settings saved."
    if is_admin and turning_https_off:
        update.schedule_restart()
        message = "HTTPS is off. NewsCast is restarting on plain HTTP."
    elif is_admin and turning_https_on:
        message = (
            "Certificate ready. Download the root CA below, trust it on each device, "
            "then use Restart to enable HTTPS."
        )

    payload = {"ok": True, "message": message, "reauth": reauth}
    if _wants_json(request):
        response: JSONResponse | RedirectResponse = JSONResponse(payload)
    elif reauth:
        response = RedirectResponse("/login", status_code=303)
    else:
        response = RedirectResponse(settings_path(tab), status_code=303)
    if reauth:
        clear_session(response)
    return response


@router.post("/settings/tls/restart")
def restart_for_tls(request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can restart NewsCast.", settings_path("device"), 403)
    if not settings.https_enabled(db):
        return _form_error(request, "Turn on Use HTTPS on the LAN first.", settings_path("device"))
    if not tls.CA_CERT.exists():
        return _form_error(
            request,
            "No certificate yet. Save General settings with HTTPS enabled first.",
            settings_path("device"),
        )
    update.schedule_restart()
    if _wants_json(request):
        return JSONResponse(
            {
                "ok": True,
                "message": f"Restarting… then open {hostname.get_share_url(db)} (not http://).",
            }
        )
    return RedirectResponse(settings_path("device"), status_code=303)


@router.get("/settings/tls/root-ca.pem", name="download_root_ca")
def download_root_ca(request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can download the root CA.", settings_path("device"), 403)
    try:
        pem = tls.root_ca_pem_bytes()
    except FileNotFoundError:
        return _form_error(
            request,
            "No root CA yet. Turn on Use HTTPS on the LAN and save settings first.",
            settings_path("device"),
            404,
        )
    return Response(
        content=pem,
        media_type="application/x-pem-file",
        headers={"Content-Disposition": 'attachment; filename="newscast-root-ca.pem"'},
    )


@router.post("/settings/updates/check")
def check_updates(request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only the household admin can check for updates.", settings_path("device"))
    if platform_managed_settings():
        return _form_error(request, PLATFORM_MANAGED_MESSAGE, settings_path("device"))
    result = update.check_latest(db)
    if _wants_json(request):
        return JSONResponse({"ok": bool(result.get("ok")), "message": result.get("message") or "Checked GitHub."})
    return RedirectResponse(settings_path("update"), status_code=303)


@router.post("/settings/updates/install")
def install_update(request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only the household admin can install updates.", settings_path("device"))
    if platform_managed_settings():
        return _form_error(request, PLATFORM_MANAGED_MESSAGE, settings_path("device"))
    try:
        result = update.install_latest(db)
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("update"))
    except Exception as exc:
        logger.exception("update install failed")
        return _form_error(request, _install_error_message(exc), settings_path("update"))
    update.schedule_restart()
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": result.get("message") or "Installing…"})
    return RedirectResponse(settings_path("update"), status_code=303)


@router.post("/settings/updates/rollback")
def rollback_update(request: Request):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only the household admin can roll back updates.", settings_path("device"))
    if platform_managed_settings():
        return _form_error(request, PLATFORM_MANAGED_MESSAGE, settings_path("device"))
    try:
        update.rollback_code()
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("backup"))
    except Exception as exc:
        logger.exception("update rollback failed")
        return _form_error(request, _install_error_message(exc), settings_path("backup"))
    update.schedule_restart()
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Rolled back to the previous app. Restarting…"})
    return RedirectResponse(settings_path("backup"), status_code=303)


@router.get("/settings/backup")
def download_backup(request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can download backups.", settings_path("backup"), 403)
    path = backup.write_backup()
    return FileResponse(path, filename=path.name, media_type="application/zip")


@router.post("/settings/backup/restore")
def restore_backup_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can restore backups.", settings_path("backup"), 403)
    data = file.file.read()
    try:
        backup.restore_backup(data)
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("backup"))
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Backup restored. Settings and sources are back."})
    return RedirectResponse(settings_path("backup"), status_code=303)


@router.post("/settings/reader/nudge-dismiss")
def dismiss_reader_setup_nudge(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    next: Annotated[str, Form()] = "/",
):
    session = session_from_request(request)
    if not session or not session.user_id:
        return RedirectResponse("/login", status_code=303)
    reader_config.clear_setup_nudge(db, session.user_id)
    nxt = safe_next(next)
    if _wants_json(request):
        return JSONResponse({"ok": True})
    return RedirectResponse(nxt, status_code=303)


@router.post("/settings/users")
def create_user_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    can_add_custom_sources: Annotated[str, Form()] = "",
    can_view_status: Annotated[str, Form()] = "",
    copy_admin_reader: Annotated[str, Form()] = "",
):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can create users.", settings_path("users"), 403)
    if platform_managed_settings():
        return _form_error(request, PLATFORM_MANAGED_MESSAGE, settings_path("device"))
    try:
        user = users_service.create_user(
            db,
            username=username,
            password=password,
            role="user",
            can_add_custom_sources=bool(can_add_custom_sources),
            can_view_status=bool(can_view_status),
        )
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("users"))
    if copy_admin_reader:
        reader_config.copy_admin_reader_settings(db, user)
    token = users_service.issue_login_token(db, user)
    share = hostname.get_public_base_url(db).rstrip("/")
    login_url = f"{share}/login/token/{token}"
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "User created.", "login_url": login_url})
    # Re-render settings users tab with QR so admin can scan once.
    return render(
        request,
        "settings.html",
        {
            **_settings_page_context(request, db, "users"),
            "login_qr_user": user.username,
            "login_qr_svg": qrcode.svg_for(login_url),
            "login_qr_url": login_url,
            "users_notice": f"Created {user.username}. Scan the QR so they can sign in once.",
        },
        db=db,
    )


@router.post("/settings/users/{user_id}/permissions")
@router.post("/settings/users/{user_id}")
def update_user_form(
    user_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    can_add_custom_sources: Annotated[str, Form()] = "",
    can_view_status: Annotated[str, Form()] = "",
    active: Annotated[str, Form()] = "",
    new_password: Annotated[str, Form()] = "",
    new_password_confirm: Annotated[str, Form()] = "",
):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can change user settings.", settings_path("users"), 403)
    if platform_managed_settings():
        return _form_error(request, PLATFORM_MANAGED_MESSAGE, settings_path("device"))
    user = db.get(User, user_id)
    if user is None:
        return _form_error(request, "User not found.", settings_path("users"), 404)

    password = new_password.strip()
    if password or new_password_confirm.strip():
        if password != new_password_confirm.strip():
            return _form_error(request, "New passwords do not match.", settings_path("users"))

    try:
        users_service.update_user(
            db,
            user,
            can_add_custom_sources=bool(can_add_custom_sources) if user.role != "admin" else True,
            can_view_status=bool(can_view_status) if user.role != "admin" else True,
            active=bool(active) if user.role != "admin" else True,
            new_password=password or None,
        )
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("users"))

    if _wants_json(request):
        return JSONResponse({"ok": True, "message": f"Updated {user.username}."})
    return render(
        request,
        "settings.html",
        {
            **_settings_page_context(request, db, "users"),
            "users_notice": f"Saved settings for {user.username}.",
        },
        db=db,
    )


@router.post("/settings/users/{user_id}/delete")
def delete_user_form(user_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can remove users.", settings_path("users"), 403)
    if platform_managed_settings():
        return _form_error(request, PLATFORM_MANAGED_MESSAGE, settings_path("device"))
    user = db.get(User, user_id)
    if user is None:
        return _form_error(request, "User not found.", settings_path("users"), 404)
    try:
        username = users_service.delete_user(db, user, actor_id=session.user_id)
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("users"))
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": f"Removed {username}."})
    return render(
        request,
        "settings.html",
        {
            **_settings_page_context(request, db, "users"),
            "users_notice": f"Removed {username}.",
        },
        db=db,
    )


@router.post("/settings/users/{user_id}/qr")
def show_user_login_qr(user_id: int, request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can issue login QR codes.", settings_path("users"), 403)
    if platform_managed_settings():
        return _form_error(request, PLATFORM_MANAGED_MESSAGE, settings_path("device"))
    user = db.get(User, user_id)
    if user is None or not user.active:
        return _form_error(request, "User not found.", settings_path("users"), 404)
    token = users_service.issue_login_token(db, user)
    share = hostname.get_public_base_url(db).rstrip("/")
    login_url = f"{share}/login/token/{token}"
    return render(
        request,
        "settings.html",
        {
            **_settings_page_context(request, db, "users"),
            "login_qr_user": user.username,
            "login_qr_svg": qrcode.svg_for(login_url),
            "login_qr_url": login_url,
        },
        db=db,
    )


@router.post("/settings/catalog/approvals")
async def save_catalog_approvals(request: Request, db: Annotated[Session, Depends(get_db)]):
    session = session_from_request(request)
    if not session or session.role != "admin":
        return _form_error(request, "Only admins can approve catalog sources.", settings_path("catalog"), 403)
    form = await request.form()
    approved = {str(key)[len("approve_") :] for key in form.keys() if str(key).startswith("approve_")}
    catalog_service.set_catalog_approvals(db, approved)
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Catalog approvals saved."})
    return RedirectResponse(settings_path("catalog"), status_code=303)


@router.post("/settings/categories")
def add_category_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    label: Annotated[str, Form()] = "",
):
    if not _is_admin(request):
        return _form_error(request, "Only admins can change categories.", settings_path("device"), 403)
    try:
        category_service.add_category(db, label)
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("categories"))
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Category added."})
    return RedirectResponse(settings_path("categories"), status_code=303)


@router.post("/settings/categories/{key}/rename")
def rename_category_form(
    key: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    label: Annotated[str, Form()] = "",
):
    if not _is_admin(request):
        return _form_error(request, "Only admins can change categories.", settings_path("device"), 403)
    try:
        category_service.rename_category(db, key, label)
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("categories"))
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Category renamed."})
    return RedirectResponse(settings_path("categories"), status_code=303)


@router.post("/settings/categories/{key}/delete")
def delete_category_form(key: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    if not _is_admin(request):
        return _form_error(request, "Only admins can change categories.", settings_path("device"), 403)
    try:
        category_service.delete_category(db, key)
    except ValueError as exc:
        return _form_error(request, str(exc), settings_path("categories"))
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": "Category removed. Sources moved to World News."})
    return RedirectResponse(settings_path("categories"), status_code=303)


@router.post("/catalog/packages/import")
def import_package_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    if not _is_admin(request):
        return _form_error(request, "Only admins can import catalog packages.", settings_path("device"), 403)
    raw = file.file.read()
    next_path = settings_path("catalog")
    try:
        result = package_service.import_package(db, json.loads(raw.decode("utf-8")))
    except (ValueError, UnicodeDecodeError) as exc:
        return _form_error(request, str(exc), next_path)
    except Exception:
        return _form_error(request, "That file is not valid package JSON.", next_path)
    added = result["created"]
    name = result["package"]["name"]
    message = f"Imported {name}. {added} new source{'s' if added != 1 else ''} added to the catalog."
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": message})
    return RedirectResponse(next_path, status_code=303)


@router.get("/catalog/packages/export")
def export_package(request: Request, db: Annotated[Session, Depends(get_db)], category: str = ""):
    if not _is_admin(request):
        return _form_error(request, "Only admins can export catalog packages.", settings_path("device"), 403)
    try:
        package = package_service.export_category(db, category, catalog_with_status(db))
    except ValueError:
        return RedirectResponse(settings_path("catalog"), status_code=303)
    filename = f"{package['id']}.json"
    return Response(
        json.dumps(package, indent=2) + "\n",
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _library_items(db: Session, user_id: int | None = None) -> list[dict]:
    query = db.query(LibraryFile)
    if user_id is not None:
        query = query.filter(LibraryFile.user_id == user_id)
    items = query.order_by(LibraryFile.created_at.desc()).all()
    return [
        {
            "id": item.id,
            "title": item.title,
            "original_name": item.original_name,
            "size": library.pretty_size(item.size),
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else "",
            "path": str(library.library_path(item)),
        }
        for item in items
    ]


def _install_error_message(exc: BaseException) -> str:
    if isinstance(exc, OSError):
        detail = exc.strerror or str(exc)
        return f"Could not replace app files ({detail}). Close other NewsCast windows and try again."
    return f"Could not install the update: {exc}"


def _form_error(request: Request, message: str, redirect: str, status_code: int = 400):
    if _wants_json(request):
        return JSONResponse({"ok": False, "message": message}, status_code=status_code)
    return RedirectResponse(redirect, status_code=303)


def _settings_error(request: Request, message: str, tab: str | None = "device"):
    if _wants_json(request):
        return JSONResponse({"ok": False, "message": message}, status_code=400)
    return RedirectResponse(settings_path(tab), status_code=303)


def _wants_json(request: Request) -> bool:
    accept = request.headers.get("accept", "")
    return "application/json" in accept or request.headers.get("x-requested-with") == "fetch"
