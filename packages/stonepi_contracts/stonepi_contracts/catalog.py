"""Shared catalog of StonePi event types (labels + audience).

Notify, the Dashboard Notifications page and apps read this so they agree on
what each event is called and who it is for. Events start **not approved** in
Notify until the admin approves them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .events import AUDIENCE_ADMIN, AUDIENCE_HOUSEHOLD, AUDIENCE_PERSONAL

APP_LABELS: dict[str, str] = {
    "newscast": "NewsCast",
    "eventtrakr": "EventTrakr",
    "pricewatch": "PriceWatch",
    "sportguide": "SportGuide",
    "pricescout": "PriceScout",
    "fileserve": "FileServe",
    "studio": "Studio",
    "pinboard": "Pinboard",
    "library": "Library",
    "ripple": "Ripple",
    "radio": "Radio",
    "carthing": "Car Thing",
    "system": "System",
}


@dataclass(frozen=True)
class EventType:
    id: str
    app: str
    label: str
    audience: str
    blurb: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


EVENT_CATALOG: tuple[EventType, ...] = (
    EventType("newscast.publication_available", "newscast", "Paper published", AUDIENCE_PERSONAL,
              "Your paper is ready to read."),
    EventType("newscast.push_available", "newscast", "Paper sent to reader", AUDIENCE_PERSONAL,
              "Your paper reached your e-reader."),
    EventType("newscast.push_missed", "newscast", "Not delivered to reader", AUDIENCE_PERSONAL,
              "Your e-reader wasn't found while NewsCast was looking; turn on File Transfer and tap Push now."),
    EventType("eventtrakr.event_approaching", "eventtrakr", "Favourite event starting", AUDIENCE_PERSONAL,
              "A favourite event is coming up."),
    EventType("eventtrakr.social_discovered", "eventtrakr", "New event from social", AUDIENCE_PERSONAL,
              "A followed account posted a new event."),
    EventType("eventtrakr.social_event_updated", "eventtrakr", "Social event updated", AUDIENCE_PERSONAL,
              "An event from a followed account changed."),
    EventType("eventtrakr.social_cancelled", "eventtrakr", "Social event cancelled", AUDIENCE_PERSONAL,
              "An event from a followed account was cancelled."),
    EventType("pricewatch.target_reached", "pricewatch", "Target price reached", AUDIENCE_PERSONAL,
              "A watched item hit your target price."),
    EventType("pricewatch.price_drop", "pricewatch", "Significant price drop", AUDIENCE_PERSONAL,
              "A watched item dropped in price."),
    EventType("pricewatch.low_rated_offer", "pricewatch", "Cheaper offer from low-rated shop", AUDIENCE_PERSONAL,
              "A shop below your minimum rating is under your target."),
    EventType("sportguide.watched_match_approaching", "sportguide", "Watched match starting", AUDIENCE_PERSONAL,
              "A team you watch plays soon."),
    EventType("pricescout.publication_released", "pricescout", "New store leaflet", AUDIENCE_HOUSEHOLD,
              "A new supermarket leaflet is out."),
    EventType("fileserve.publication_created", "fileserve", "New page published", AUDIENCE_HOUSEHOLD,
              "Someone published a new FileServe page."),
    EventType("studio.site_published", "studio", "Game or app published", AUDIENCE_HOUSEHOLD,
              "A new Studio game or app is live."),
    EventType("pinboard.reminder_due", "pinboard", "Reminder due", AUDIENCE_PERSONAL,
              "A reminder is due today (yours, or the household's if unassigned)."),
    EventType("pinboard.notice_posted", "pinboard", "New notice", AUDIENCE_HOUSEHOLD,
              "Someone posted a notice."),
    EventType("library.content_installed", "library", "Content installed", AUDIENCE_HOUSEHOLD,
              "New offline content like Wikipedia is ready to read."),
    EventType("library.download_failed", "library", "Download failed", AUDIENCE_ADMIN,
              "An offline content download could not finish."),
    EventType("library.update_available", "library", "Content update available", AUDIENCE_ADMIN,
              "A newer edition of installed offline content is out."),
    EventType("library.storage_missing", "library", "Library storage missing", AUDIENCE_ADMIN,
              "The drive holding offline content is not connected."),
    EventType("library.backup_capacity", "library", "Library backup won't fit", AUDIENCE_ADMIN,
              "The backup drive can't fit the offline library content."),
    EventType("carthing.spotify_expiring", "carthing", "Spotify sign-in expiring", AUDIENCE_ADMIN,
              "The Car Thing's Spotify sign-in runs out within 14 days; reconnect to start a fresh 6 months."),
    EventType("carthing.spotify_expired", "carthing", "Spotify sign-in expired", AUDIENCE_ADMIN,
              "The Car Thing can't show or control music until Spotify is reconnected."),
    EventType("system.disk_warning", "system", "Disk warning", AUDIENCE_ADMIN,
              "The Pi is running low on disk space."),
    EventType("system.ai_unavailable", "system", "AI unavailable", AUDIENCE_ADMIN,
              "Every AI model for a feature failed, so the app is using its non-AI fallback."),
    EventType("system.network_backup_failed", "system", "Network backup failed", AUDIENCE_ADMIN,
              "The copy to the network share didn't finish or didn't check out. The local backup is fine."),
    EventType("system.network_backup_sent", "system", "Network backup sent", AUDIENCE_ADMIN,
              "A new copy reached the network share and its checksum matched."),
)

_BY_ID = {e.id: e for e in EVENT_CATALOG}


def event_type(event_id: str) -> EventType | None:
    return _BY_ID.get(str(event_id or "").strip())


def events_for_app(app_id: str) -> list[EventType]:
    app = str(app_id or "").strip()
    return [e for e in EVENT_CATALOG if e.app == app]


def app_label(app_id: str) -> str:
    app = str(app_id or "").strip()
    return APP_LABELS.get(app, app.replace("_", " ").title() or "Other")


def grouped_catalog(events: list[EventType] | tuple[EventType, ...] | None = None) -> list[dict[str, Any]]:
    """Events grouped by app, in catalog order: ``[{id, label, events: [...]}]``."""
    groups: dict[str, list[EventType]] = {}
    for ev in EVENT_CATALOG if events is None else events:
        groups.setdefault(ev.app, []).append(ev)
    return [{"id": app, "label": app_label(app), "events": evs} for app, evs in groups.items()]
