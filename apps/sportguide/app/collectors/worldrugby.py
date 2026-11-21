from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx

from app.collectors.base import ListingRow

logger = logging.getLogger("sportguide.worldrugby")

# International rugby from World Rugby's own fixtures feed: the JSON behind
# world.rugby/tournaments/fixtures-results. Kick-offs come as UTC epoch millis,
# so no timezone guessing. It has no broadcasters: Now shows the channel
# AusSportGuide lists for the same match (merged when listings are read, see
# db.merge_rugby_duplicates) or "Check guide".

SOURCE_ID = "worldrugby"
API_URL = "https://api.wr-rims-prod.pulselive.com/rugby/v3/match"
PAGE_URL = "https://www.world.rugby/tournaments/fixtures-results"
USER_AGENT = "StonePi-SportGuide/0.0.11 (household LAN; +https://github.com/ast0ne1)"
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
PAGE_SIZE = 100
MAX_PAGES = 6
DAYS_BACK = 1
DAYS_AHEAD = 8

# Tournaments between national teams. Club competitions (Top 14, Premiership,
# Pro D2, URC, Champions Cup...) stay out: the feed lists hundreds of them.
_INTERNATIONAL = re.compile(
    r"internationals|nations championship|nations cup|six nations|rugby championship|"
    r"world cup|pacific nations|pacific four|wxv|sevens|\b7s\b|autumn nations|"
    r"\btests?\b|lions|rugby europe (?:championship|trophy|conference)|"
    r"africa cup|asia rugby|americas rugby|olympic|u20 championship|u20 trophy",
    re.I,
)
_YEAR = re.compile(r"\s+\d{4}(?:[-/]\d{2,4})?$")
_SPORTS = {"MRU", "WRU", "MRS", "WRS"}


def _external_id(match_id: str) -> str:
    return hashlib.sha1(f"worldrugby|{match_id}".encode("utf-8")).hexdigest()[:16]


def _competition(match: dict) -> str:
    events = match.get("events") or []
    label = str((events[0] or {}).get("label") or "") if events else ""
    return label or str(match.get("competition") or "")


def is_international(competition: str) -> bool:
    return bool(_INTERNATIONAL.search(competition or "")) and "super cup" not in (competition or "").lower()


def parse_matches(payload: dict) -> list[ListingRow]:
    rows: list[ListingRow] = []
    for match in payload.get("content") or []:
        sport = str(match.get("sport") or "").upper()
        competition = _competition(match)
        if sport not in _SPORTS or not is_international(competition):
            continue
        teams = [str(t.get("name") or "").strip() for t in match.get("teams") or []]
        millis = (match.get("time") or {}).get("millis")
        if len(teams) != 2 or not all(teams) or not isinstance(millis, (int, float)):
            continue
        if sport.startswith("W"):
            teams = [f"{t} W" for t in teams]
        starts = datetime.fromtimestamp(millis / 1000, timezone.utc)
        rows.append(
            ListingRow(
                external_id=_external_id(str(match.get("matchId") or f"{teams}{millis}")),
                source_id=SOURCE_ID,
                sport="rugby",
                league="Sevens" if sport.endswith("S") else "Internationals",
                title=f"{teams[0]} v {teams[1]} | {_YEAR.sub('', competition)}",
                starts_at=starts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                source_url=PAGE_URL,
            )
        )
    return rows


def _get(client: httpx.Client, start: str, end: str, page: int) -> dict:
    resp = client.get(
        API_URL,
        params={"startDate": start, "endDate": end, "sort": "asc", "pageSize": PAGE_SIZE, "page": page},
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    resp.raise_for_status()
    return resp.json()


def fetch_listings(*, now: datetime | None = None) -> list[ListingRow]:
    now = now or datetime.now(timezone.utc)
    start = (now - timedelta(days=DAYS_BACK)).strftime("%Y-%m-%d")
    end = (now + timedelta(days=DAYS_AHEAD)).strftime("%Y-%m-%d")
    rows: dict[str, ListingRow] = {}
    with httpx.Client(timeout=HTTP_TIMEOUT, follow_redirects=True) as client:
        page = 0
        while page < MAX_PAGES:
            payload = _get(client, start, end, page)
            for row in parse_matches(payload):
                rows[row.external_id] = row
            pages = int((payload.get("pageInfo") or {}).get("numPages") or 1)
            page += 1
            if page >= pages:
                break
    logger.info("worldrugby fetched %s international rows", len(rows))
    return list(rows.values())
