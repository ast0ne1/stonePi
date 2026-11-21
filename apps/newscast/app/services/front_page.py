"""Front page view (F25): the day's stories laid out like a printed broadsheet.

Three sources over data NewsCast already has:

- **Live**: everything ingested for the day within retention, keyword filters only.
- **Briefing**: exactly the Briefing page's list for that day.
- **Paper**: the issue frozen at publish time (``news-<date>.json`` beside the EPUB).

Placement is deterministic, never an AI call: rank by (importance desc, has photo,
published desc), then fill lead → rail → second band → sections, with importance 1–2
stories as "In brief" at the end of each section.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import env
from app.models import Feed, Story
from app.services import user_settings as user_settings_service
from app.services.categories import BUILTIN_LABELS, DEFAULT_CATEGORY

SOURCES = ("live", "briefing", "paper")
SOURCE_LABELS = {"live": "Live", "briefing": "Briefing", "paper": "Paper"}
DEFAULT_SOURCE = "briefing"
START_CHOICES = (("briefing", "Briefing"), ("paper", "Front page"))

RAIL_MAX = 4
BAND_MAX = 3
LIVE_MAX = 120  # a front page, not an archive: Live "All" stops here

_TAG_RE = re.compile(r"<[^>]+>")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[\"'“‘(\[]?[A-ZÆØÅÄÖÜ0-9])")


# ── Settings ─────────────────────────────────────────────────────────────────────────


def normalize_source(value: str | None) -> str:
    key = (value or "").strip().lower()
    return key if key in SOURCES else ""


def stored_source(db: Session, user_id: int) -> str:
    return normalize_source(user_settings_service.get_value(db, user_id, "front_source")) or DEFAULT_SOURCE


def remember_source(db: Session, user_id: int, source: str) -> None:
    if normalize_source(source):
        user_settings_service.set_value(db, user_id, "front_source", source)


def start_on(db: Session, user_id: int) -> str:
    """"briefing" (default) or "paper": what a bare ``/`` opens for this person."""
    value = (user_settings_service.get_value(db, user_id, "front_start") or "").strip().lower()
    return "paper" if value == "paper" else "briefing"


# ── Story rows ───────────────────────────────────────────────────────────────────────


def _plain(text: str) -> str:
    return " ".join(_TAG_RE.sub(" ", text or "").split())


def split_standfirst(summary: str) -> tuple[str, str]:
    """(first sentence, the rest) of a summary, as plain text."""
    text = _plain(summary)
    if not text:
        return "", ""
    parts = _SENTENCE_RE.split(text, maxsplit=1)
    first = parts[0].strip()
    if len(first) > 320:
        # One long run-on "sentence": cut at a word, the rest carries on below.
        cut = first[:300].rsplit(" ", 1)[0]
        return cut + "…", "…" + text[len(cut):].strip()
    return first, (parts[1].strip() if len(parts) > 1 else "")


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _parse_when(value) -> datetime | None:
    if isinstance(value, datetime):
        return _aware(value)
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return _aware(datetime.fromisoformat(raw.replace("Z", "+00:00")))
    except ValueError:
        return None


@dataclass(eq=False)
class FrontStory:
    id: int | None
    title: str
    summary: str
    source: str
    category: str
    category_label: str
    importance: int
    image_url: str = ""
    url: str = ""
    open_url: str = ""
    published_at: datetime | None = None
    lang: str = ""
    favourited: bool = False
    longread: bool = False
    exists: bool = True  # Paper: the story is still in the database (actions work)
    standfirst: str = ""
    body: str = ""

    def __post_init__(self) -> None:
        self.standfirst, self.body = split_standfirst(self.summary)

    @property
    def has_photo(self) -> bool:
        return bool(self.image_url)

    @property
    def time_label(self) -> str:
        when = self.published_at
        return when.astimezone().strftime("%H:%M") if when else ""

    @property
    def day_label(self) -> str:
        when = self.published_at
        return when.astimezone().strftime("%d %b").lstrip("0") if when else ""


def _labels_for(db: Session) -> dict[str, str]:
    from app.services.categories import category_labels

    return category_labels(db)


def story_rows(db: Session, stories: list[Story], *, user_id: int) -> list[FrontStory]:
    """FrontStory rows for live Story objects (Live and Briefing sources)."""
    from app.services import article_links
    from app.services.importance import effective_importance

    feeds = {feed.name: feed for feed in db.query(Feed).filter(Feed.user_id == user_id).all()}
    labels = _labels_for(db)
    rows: list[FrontStory] = []
    for story in stories:
        feed = feeds.get(story.source_name)
        category = getattr(feed, "category", None) or DEFAULT_CATEGORY
        rows.append(
            FrontStory(
                id=story.id,
                title=story.title or "",
                summary=story.summary or "",
                source=story.source_name or "",
                category=category,
                category_label=labels.get(category) or BUILTIN_LABELS.get(category, category),
                importance=effective_importance(story, category=category),
                image_url=story.image_url or "",
                url=story.canonical_url or "",
                open_url=article_links.story_open_url(db, story, feeds) or story.canonical_url or "",
                published_at=_aware(story.published_at or story.created_at),
                lang=story.content_lang or "",
                favourited=bool(story.favourited),
                longread=bool(story.saved),
            )
        )
    return rows


def paper_rows(db: Session, data: dict, *, user_id: int) -> list[FrontStory]:
    """FrontStory rows from a stored paper JSON. Actions only for stories that still exist."""
    from app.services import article_links

    ids = []
    for item in data.get("stories") or []:
        try:
            ids.append(int(item.get("id")))
        except (TypeError, ValueError):
            continue
    live = {}
    if ids:
        live = {
            story.id: story
            for story in db.query(Story).filter(Story.user_id == user_id).filter(Story.id.in_(ids)).all()
        }
    feeds = {feed.name: feed for feed in db.query(Feed).filter(Feed.user_id == user_id).all()}
    rows: list[FrontStory] = []
    for item in data.get("stories") or []:
        if item.get("saved"):
            continue  # long-reads appended to the paper are articles, not front-page news
        try:
            story_id = int(item.get("id"))
        except (TypeError, ValueError):
            story_id = None
        story = live.get(story_id) if story_id is not None else None
        try:
            importance = max(1, min(5, int(item.get("importance") or 3)))
        except (TypeError, ValueError):
            importance = 3
        url = str(item.get("url") or "")
        rows.append(
            FrontStory(
                id=story_id if story is not None else None,
                title=str(item.get("title") or ""),
                summary=str(item.get("summary") or ""),
                source=str(item.get("source") or ""),
                category=str(item.get("category") or DEFAULT_CATEGORY),
                category_label=str(item.get("category_label") or item.get("category") or ""),
                importance=importance,
                image_url=str(item.get("image_url") or ""),
                url=url,
                open_url=(article_links.story_open_url(db, story, feeds) if story is not None else "") or url,
                published_at=_parse_when(item.get("published_at")),
                lang=str(item.get("content_lang") or ""),
                favourited=bool(story.favourited) if story is not None else False,
                longread=bool(story.saved) if story is not None else False,
                exists=story is not None,
            )
        )
    return rows


# ── Sources ──────────────────────────────────────────────────────────────────────────


def live_stories(db: Session, day: str, *, user_id: int, now: datetime | None = None) -> list[Story]:
    """Everything ingested for the day within retention. Keyword filters still apply (the
    user's "never show me"); the Briefing limit, importance floor and category mix don't."""
    from app.services import briefing

    window = briefing._day_window(day, now=now) if day != "all" else None
    query = (
        db.query(Story)
        .filter(Story.user_id == user_id)
        .filter(briefing._story_age() >= briefing.retention_cutoff())
        .filter((Story.saved.is_(False)) | (Story.saved.is_(None)))
    )
    if window is not None:
        start, end = window
        low = (start.astimezone(timezone.utc) - timedelta(days=1)).replace(tzinfo=None)
        high = (end.astimezone(timezone.utc) + timedelta(days=1)).replace(tzinfo=None)
        query = query.filter(Story.published_at >= low).filter(Story.published_at < high)
    stories = query.order_by(briefing._story_age().desc()).all()
    stories = [story for story in stories if briefing._in_day(story, window)]
    return briefing._apply_keyword_filters(db, stories)


def briefing_source_stories(db: Session, day: str, *, user_id: int, now: datetime | None = None) -> list[Story]:
    """The Briefing page's list for that day, the same order, minus long-reads."""
    from app.services.briefing import current_stories

    return [story for story in current_stories(db, day=day, user_id=user_id, now=now) if not story.saved]


def available_papers(*, user_id: int) -> list[date]:
    """Days with a published main paper on disk (EPUB), newest first."""
    from app.services.briefing import briefing_dir_for
    from app.services.paper_naming import day_from_briefing_path

    days = set()
    for path in briefing_dir_for(user_id).glob("news-????-??-??.epub"):
        day = day_from_briefing_path(path.stem)
        if day is not None:
            days.add(day)
    return sorted(days, reverse=True)


# ── Layout ───────────────────────────────────────────────────────────────────────────


@dataclass
class Section:
    key: str
    label: str
    stories: list[FrontStory] = field(default_factory=list)
    briefs: list[FrontStory] = field(default_factory=list)


@dataclass
class Layout:
    lead: FrontStory | None = None
    rail: list[FrontStory] = field(default_factory=list)
    band: list[FrontStory] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    count: int = 0

    @property
    def empty(self) -> bool:
        return self.lead is None


def rank(stories: list[FrontStory]) -> list[FrontStory]:
    """Importance first, then stories with a photo, then newest; undated ones last."""
    return sorted(
        stories,
        key=lambda s: (-s.importance, not s.has_photo, -s.published_at.timestamp() if s.published_at else float("inf")),
    )


def _section_order(keys: list[str]) -> list[str]:
    """The Briefing's category order: built-ins first, then the rest as they appear."""
    order = [key for key in BUILTIN_LABELS if key in keys]
    return order + [key for key in keys if key not in order]


def build_layout(stories: list[FrontStory], *, lead: FrontStory | None = None) -> Layout:
    """Fill lead → rail (importance 4+) → band (next 3–4s) → sections; 1–2s go to In brief."""
    unique: list[FrontStory] = []
    seen: set[int] = set()
    for story in stories:
        if not story.title.strip() or id(story) in seen:
            continue
        seen.add(id(story))
        unique.append(story)
    if not unique:
        return Layout()
    ranked = rank(unique)
    top = lead if lead is not None and id(lead) in seen else ranked[0]
    rest = [story for story in ranked if story is not top]

    rail = [story for story in rest if story.importance >= 4][:RAIL_MAX]
    if len(rail) < 2:
        # A quiet day: the rail still carries the next best stories rather than standing empty.
        for story in rest:
            if len(rail) >= 3:
                break
            if all(story is not picked for picked in rail):
                rail.append(story)
    taken = {id(story) for story in rail}
    rest = [story for story in rest if id(story) not in taken]

    band = [story for story in rest if story.importance >= 3][:BAND_MAX]
    if len(band) < BAND_MAX:
        band = []  # a two-story band doesn't line up; those stories go to their sections
    taken = {id(story) for story in band}
    rest = [story for story in rest if id(story) not in taken]

    by_key: dict[str, Section] = {}
    for story in rest:
        section = by_key.get(story.category)
        if section is None:
            section = by_key[story.category] = Section(story.category, story.category_label or story.category)
        (section.stories if story.importance >= 3 else section.briefs).append(story)
    sections = [by_key[key] for key in _section_order(list(by_key))]
    return Layout(lead=top, rail=rail, band=band, sections=sections, count=len(unique))


# ── Dateline ─────────────────────────────────────────────────────────────────────────


def long_date(day: date) -> str:
    """"Saturday 21 November 2026" (no zero padding, on every OS)."""
    return f"{day.strftime('%A')} {day.day} {day.strftime('%B')} {day.year}"


def date_range(first: date, last: date) -> str:
    """"15 – 21 November 2026", "28 October – 3 November 2026"."""
    if first == last:
        return long_date(first)
    if first.year != last.year:
        return f"{first.day} {first.strftime('%B')} {first.year} – {last.day} {last.strftime('%B')} {last.year}"
    if first.month != last.month:
        return f"{first.day} {first.strftime('%B')} – {last.day} {last.strftime('%B')} {last.year}"
    return f"{first.day} – {last.day} {last.strftime('%B')} {last.year}"


def retention_range(today: date) -> tuple[date, date]:
    return today - timedelta(days=max(1, env.story_retention_days) - 1), today
