"""Print-hidden and screen-reader-only page parts never reach a story (ABC score rail)."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import ArticleCache, Base, Story
from app.services import settings
from app.services.text_cleanup import (
    EXTRACT_V2_KEY,
    extract_text,
    repair_extracts_once,
    strip_hidden_elements,
    strip_score_rail,
)

ARTICLE = [
    "Fox Cricket has rested Usman Khawaja and David Warner from commentary duties during Australia's T20 series against England.",
    "The decision comes as Cricket Australia's board unanimously backed Pat Cummins as captain of Australia's men's Test and one-day teams.",
    "Cummins met with the chair and chief executive on Friday and says he will take part in the governing body's upcoming forum.",
    "Cummins has been Australia's Test captain since 2021 and led Australia to the 2023 50-over World Cup title.",
]


def _fixture(n: int) -> str:
    label = f"Mon, {n} Sept, 11:00 pm, Final score, QUE {300 + n}, NSW 6/{350 + n}"
    return (
        f'<li><a class="Fixture_link__Wymq0" href="/news/sport/score-centre/{n}" aria-label="{label}">'
        f'<article class="Fixture_fixture__GXoPd"><span class="ScreenReaderOnly_srOnly__bnJwm"><p>{label}</p></span>'
        f'<time>Mon {n} Sept</time><span>QUE</span><span>{300 + n}</span><span>NSW</span><span>6/{350 + n}</span></article></a></li>'
    )


def _abc_page() -> str:
    rail = "".join(_fixture(n) for n in range(1, 40))
    body = "".join(f"<p>{line}</p>" for line in ARTICLE)
    return (
        "<html><head><title>Khawaja and Warner taken off commentary</title></head><body>"
        '<main id="content"><div class="ScoreRail_container__Nw2sU Article_hidePrint__yWjxi">'
        f'<ol id="scrollCarousel" class="ScoreRail_carousel__P7Bfk" aria-label="Carousel">{rail}</ol></div>'
        "<article><h1>Usman Khawaja and David Warner sidelined from commentary duties</h1>"
        f"<p>In short:</p>{body}</article>"
        '<aside class="Article_hidePrint__yWjxi"><h2>The ABC of SPORT</h2><p>Sports content to make you think, delivered each Saturday by email to your inbox.</p></aside>'
        "</main></body></html>"
    )


def test_score_rail_and_promos_are_dropped_in_both_modes():
    for strict in (False, True):
        text, _fell_back = extract_text(_abc_page(), strict=strict)
        assert "Final score" not in text and "QUE 301" not in text and "6/351" not in text
        assert "ABC of SPORT" not in text
        for line in ARTICLE:
            assert line in text
        assert text.index("Fox Cricket") < 200  # the story opens the text


def test_other_hidden_markers_and_untouched_pages():
    page = (
        "<html><body><main><article>"
        '<span class="visually-hidden">Image caption,</span>'
        '<p class="d-print-none">Share this with friends now</p>'
        + "".join(f"<p>{line}</p>" for line in ARTICLE)
        + "</article></main></body></html>"
    )
    cleaned = strip_hidden_elements(page)
    assert "Image caption" not in cleaned and "Share this with friends" not in cleaned
    plain = "<html><body><p>Nothing hidden here.</p></body></html>"
    assert strip_hidden_elements(plain) is plain  # no marker: returned as it came
    assert strip_hidden_elements("<<<not html") == "<<<not html"
    assert strip_hidden_elements("") == ""


PASTED = (
    "Mon, 21 Sept, 11:00 pm, Final score, QUE 358, NSW 6/359 Tue, 22 Sept, 11:00 pm, Final score, IAW 6/338, AAW 8/341 "
    "Thu, 1 Oct, 2:00 pm, Final score, VIW -, SAS - Thu, 1 Oct, 11:00 pm, Final score, INA 167 & 9/310, AUA 358 & 4/173d "
    "Thu, 22 Oct, 12:00 am, Final score, SAF 9/425d, AUS 99 & 295 f/o Sat, 21 Nov, 12:00 am, Live score, AUS -, ENG - "
    "Sun, 22 Nov, 10:30 am, Game not started, NSW versus QUE Tue, 1 Dec, 7:10 pm, Game not started, versus "
    "Fri, 1 Jan 2027, 4:00 pm, Game not started, MER versus SYS Wed, 20 Jan 2027, 7:15 pm, Game not started, versus "
    "Josh Hazlewood backs Australia captain Pat Cummins as sandpaper saga continues In short: Josh Hazlewood has "
    "publicly defended Pat Cummins amid speculation about his future as Australian men's Test captain."
)


def test_strip_score_rail_from_stored_text():
    assert strip_score_rail(PASTED).startswith("Josh Hazlewood backs Australia captain Pat Cummins")
    assert "versus" not in strip_score_rail(PASTED)
    lines = "\n".join(["Sat, 21 Nov, 12:00 am, Live score, AUS -, ENG -"] * 4 + ["The story starts here."])
    assert strip_score_rail(lines) == "The story starts here."
    # One date-and-score sentence in a real story is left alone.
    one = "Mon, 21 Sept, 11:00 pm, Final score, QUE 358, NSW 6/359 was a thriller, the coach said."
    assert strip_score_rail(one) == one


def _session() -> Session:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    return Session(engine)


def test_repair_runs_once_and_empties_the_article_cache():
    db = _session()
    db.add(ArticleCache(canonical_url="https://www.abc.net.au/news/x", title="x", excerpt=PASTED))
    bad = Story(
        title="Josh Hazlewood backs Cummins", summary=PASTED, raw_excerpt=PASTED, source_name="ABC Sport",
        canonical_url="https://www.abc.net.au/news/x", content_hash="a", cluster_key="a",
    )
    fine = Story(
        title="Other", summary="A normal summary. Nothing to see.", raw_excerpt="A normal summary.", source_name="BBC",
        canonical_url="https://example.com/y", content_hash="b", cluster_key="b",
    )
    db.add_all([bad, fine])
    db.commit()
    assert repair_extracts_once(db) == 1
    assert db.query(ArticleCache).count() == 0
    db.refresh(bad)
    assert bad.summary.startswith("Josh Hazlewood backs") and "Final score" not in bad.raw_excerpt
    assert db.get(Story, fine.id).summary == "A normal summary. Nothing to see."
    assert settings.get_value(db, EXTRACT_V2_KEY) == "1"
    db.add(ArticleCache(canonical_url="https://example.com/z", title="z", excerpt="kept"))
    db.commit()
    assert repair_extracts_once(db) == 0  # once per install
    assert db.query(ArticleCache).count() == 1
