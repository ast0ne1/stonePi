"""Emit PriceScout leaflet/publication events via StonePi Notify."""

from __future__ import annotations

import json
import logging
from typing import Any

from app import db

logger = logging.getLogger("pricescout.notify")

SEEN_KEY = "seen_catalog_ids"


def _catalog_id_from_row(row: dict[str, Any]) -> str | None:
    raw = row.get("raw")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            raw = None
    if isinstance(raw, dict):
        cid = str(raw.get("catalog_id") or "").strip()
        if cid:
            return cid
    # Fallback: publication deep-link in catalog_url
    url = str(row.get("catalog_url") or "")
    if "publication=" in url:
        part = url.split("publication=", 1)[1]
        cid = part.split("&", 1)[0].strip()
        if cid:
            return cid
    return None


def catalog_ids_from_rows(rows: list[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for row in rows:
        cid = _catalog_id_from_row(row)
        if cid:
            out.add(cid)
    return out


def _load_seen() -> dict[str, list[str]]:
    raw = db.get_pref("local", SEEN_KEY, "{}")
    try:
        data = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): [str(x) for x in (v or [])] if isinstance(v, list) else [] for k, v in data.items()}


def _save_seen(seen: dict[str, list[str]]) -> None:
    db.set_pref("local", SEEN_KEY, json.dumps(seen))


def emit_publication_released(
    *,
    store_name: str,
    source_id: str,
    catalog_ids: list[str],
    url: str | None = None,
    offer_count: int | None = None,
) -> bool:
    try:
        from stonepi_contracts import EventEnvelope, emit_event

        many = len(catalog_ids) > 1
        summary = f"{len(catalog_ids)} new leaflets from {store_name}" if many else f"New leaflet from {store_name}"
        if offer_count:
            summary = f"{summary} · {offer_count} offers"
        return emit_event(
            EventEnvelope(
                id="pricescout.publication_released",
                source="pricescout",
                title=f"PriceScout: {store_name}",
                summary=summary[:500],
                severity="info",
                audience="household",
                dedupe_key=f"pricescout:publication:{source_id}:{'+'.join(catalog_ids)}"[:200],
                url=url,
                data={
                    "source_id": source_id,
                    "catalog_id": catalog_ids[0],
                    "catalog_ids": catalog_ids,
                    "store": store_name,
                },
            )
        )
    except Exception:
        logger.debug("emit_publication_released failed", exc_info=True)
        return False


def note_source_catalogs(
    source_id: str,
    rows: list[dict[str, Any]],
    *,
    store_name: str | None = None,
) -> dict:
    """Track catalog ids after a refresh; send one alert for all newly seen ones.

    A store often publishes several leaflets at once; one alert each looked like duplicates.

    First observation for a source seeds silently (avoids a flood on first install).
    """
    catalogs = catalog_ids_from_rows(rows)
    if not catalogs:
        return {"new": 0, "seeded": False, "notified": 0}

    seen = _load_seen()
    previous = set(seen.get(source_id) or [])
    name = (store_name or source_id).strip() or source_id
    if not previous:
        seen[source_id] = sorted(catalogs)
        _save_seen(seen)
        return {"new": 0, "seeded": True, "notified": 0, "catalogs": len(catalogs)}

    fresh = catalogs - previous
    notified = 0
    if fresh:
        new_rows = [row for row in rows if _catalog_id_from_row(row) in fresh]
        url = next((u for row in new_rows if (u := (row.get("catalog_url") or "").strip())), None)
        if emit_publication_released(
            store_name=name,
            source_id=source_id,
            catalog_ids=sorted(fresh),
            url=url,
            offer_count=len(new_rows),
        ):
            notified = 1
    # Cap history so prefs stay small, but never forget a current leaflet: it would alert again.
    older = sorted(previous - catalogs)[-max(0, 40 - len(catalogs)):] if len(catalogs) < 40 else []
    seen[source_id] = sorted(catalogs | set(older))
    _save_seen(seen)
    return {"new": len(fresh), "seeded": False, "notified": notified, "catalogs": len(catalogs)}
