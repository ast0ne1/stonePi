"""Article text extraction modes and page-furniture cleanup.

Standard keeps everything trafilatura finds (the long-standing behaviour). Strict uses
trafilatura's precision mode and drops known page furniture ("Advertisement", "Loading",
video rails, empty JS date stamps). Strict falls back to Standard when it finds no
article text, so a story is never left empty. Sources opt in per feed.

Both modes first drop elements a page itself marks as not part of the article: hidden
when printed (``hidePrint``, ``no-print``, ``d-print-none``...) or only for screen readers
(``sr-only``, ``visually-hidden``...). ABC News puts a score rail of ~200 cricket fixtures
inside ``<main>``, each with a screen-reader sentence, which trafilatura otherwise reads as
the story's opening paragraphs.
"""

from __future__ import annotations

import re

import trafilatura
from sqlalchemy.orm import Session

STANDARD = "standard"
STRICT = "strict"
TEXT_CLEANUP_CHOICES = [
    (STANDARD, "Standard"),
    (STRICT, "Strict — drop ads and page furniture"),
]
TEXT_CLEANUP_IDS = {value for value, _label in TEXT_CLEANUP_CHOICES}
TIDY_DONE_KEY = "tidy_page_furniture_v1"
EXTRACT_V2_KEY = "extract_hidden_elements_v2"

# Class names pages use for "not printed" and "screen readers only": never article body.
_HIDDEN_CLASS_RE = re.compile(
    r"hidePrint|hide-print|no-?print|print-?hidden|hidden-print|d-print-none"
    r"|sr-only|srOnly|screen-?reader|ScreenReaderOnly|visually-?hidden|visuallyhidden",
    re.I,
)

# Whole lines that are page chrome, never article text (compared case-insensitively).
_FURNITURE_LINES = {
    "advertisement",
    "loading",
    "loading...",
    "loading…",
    "latest in videos",
}
# JS-filled timestamps that arrive empty, e.g. "Updated ,first published".
_EMPTY_STAMP_RE = re.compile(r"^(updated\s*,?\s*)?(first published)?$", re.I)


def normalize_text_cleanup(value: str | None) -> str:
    key = (value or "").strip().lower()
    return key if key in TEXT_CLEANUP_IDS else STANDARD


def _is_furniture(line: str) -> bool:
    text = line.strip()
    if not text:
        return False
    if text.lower() in _FURNITURE_LINES:
        return True
    return bool(_EMPTY_STAMP_RE.fullmatch(text))


def tidy_lines(text: str, *, title: str = "") -> str:
    """Remove whole lines of known page furniture, and a leading copy of the headline."""
    lines = [line for line in (text or "").splitlines() if not _is_furniture(line)]
    if title:
        while lines and not lines[0].strip():
            lines.pop(0)
        if lines and lines[0].strip() == title.strip():
            lines.pop(0)
    return "\n".join(lines).strip()


def strip_hidden_elements(html: str) -> str:
    """The page without print-hidden and screen-reader-only elements (and their children).
    Returns the HTML unchanged when there's nothing to drop or it can't be parsed."""
    if not html or not _HIDDEN_CLASS_RE.search(html):
        return html
    try:
        from lxml import html as lxml_html

        doc = lxml_html.fromstring(html)
        hidden = [el for el in doc.iter() if isinstance(el.tag, str) and _HIDDEN_CLASS_RE.search(el.get("class") or "")]
        if not hidden:
            return html
        for el in hidden:
            if el.getparent() is not None:
                el.drop_tree()
        return lxml_html.tostring(doc, encoding="unicode")
    except Exception:  # noqa: BLE001 - a page lxml can't read goes to trafilatura as it came
        return html


def extract_text(html: str, *, strict: bool = False) -> tuple[str, bool]:
    """(text, used_standard_fallback). Standard mode never reports a fallback."""
    html = strip_hidden_elements(html)
    standard = lambda: (  # noqa: E731
        trafilatura.extract(html, include_comments=False, include_tables=False) or ""
    ).strip()
    if not strict:
        return standard(), False
    precise = (
        trafilatura.extract(html, include_comments=False, include_tables=False, favor_precision=True) or ""
    ).strip()
    precise = tidy_lines(precise)
    if precise:
        return precise, False
    return tidy_lines(standard()), True


def tidy_stored_stories(db: Session) -> int:
    """One-off: strip page furniture from stories already stored. Returns stories changed."""
    from app.models import Story

    changed = 0
    for story in db.query(Story).all():
        summary = tidy_lines(story.summary or "", title=story.title or "")
        excerpt = tidy_lines(story.raw_excerpt or "", title=story.title or "")
        if summary != (story.summary or "").strip() or excerpt != (story.raw_excerpt or "").strip():
            # Keep something readable if a story was nothing but furniture.
            story.summary = summary or story.title
            story.raw_excerpt = excerpt
            changed += 1
    db.commit()
    return changed


# One ABC score-rail fixture as it reads once extracted, e.g.
#   "Mon, 21 Sept, 11:00 pm, Final score, QUE 358, NSW 6/359"
#   "Sat, 21 Nov, 12:00 am, Live score, AUS -, ENG -"
#   "Fri, 1 Jan 2027, 4:00 pm, Game not started, MER versus SYS"   (teams may be blank)
_TEAM = r"[A-Z][A-Z0-9]{1,3}"
_SCORE = r"(?:-|\d+(?:/\d+)?d?(?: & \d+(?:/\d+)?d?)?(?: f/o)?)"
_FIXTURE_RE = re.compile(
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{1,2} [A-Z][a-z]{2,4}(?: \d{4})?, \d{1,2}:\d{2} [ap]m, "
    r"[A-Z][a-z]+(?: [a-z]+){0,3}, "
    rf"(?:(?:{_TEAM} )?versus(?: {_TEAM}(?![a-z]))?|{_TEAM} {_SCORE}, {_TEAM} {_SCORE})"
    r"[ \t]*\n?"
)


def strip_score_rail(text: str) -> str:
    """Remove score-rail fixtures (three or more) from already-extracted text; anything
    else is left as it was."""
    if not text or len(_FIXTURE_RE.findall(text)) < 3:
        return text or ""
    cleaned = _FIXTURE_RE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


def repair_extracts_once(db: Session) -> int:
    """One-off for the hidden-element fix: empty the article cache (its excerpts never
    expire, so ABC pages would keep their score rail) and strip the rail from stories
    already stored. Returns stories changed; tracked in settings."""
    from app.models import ArticleCache, Story
    from app.services import settings
    from app.services.briefing import digest_blurb

    if settings.get_value(db, EXTRACT_V2_KEY).strip() == "1":
        return 0
    db.query(ArticleCache).delete()
    changed = 0
    for story in db.query(Story).filter(
        (Story.summary.like("%score, %")) | (Story.raw_excerpt.like("%score, %")) | (Story.summary.like("%versus%"))
    ).all():
        summary = strip_score_rail(story.summary or "")
        excerpt = strip_score_rail(story.raw_excerpt or "")
        if summary == (story.summary or "").strip() and excerpt == (story.raw_excerpt or "").strip():
            continue
        story.raw_excerpt = excerpt
        story.summary = summary or digest_blurb(excerpt, limit=400) or story.title
        changed += 1
    db.commit()
    settings.set_value(db, EXTRACT_V2_KEY, "1")
    return changed


def run_tidy_once(db: Session) -> int:
    """Run the stored-story tidy-up a single time per install (tracked in settings)."""
    from app.services import settings

    if settings.get_value(db, TIDY_DONE_KEY).strip() == "1":
        return 0
    changed = tidy_stored_stories(db)
    settings.set_value(db, TIDY_DONE_KEY, "1")
    return changed
