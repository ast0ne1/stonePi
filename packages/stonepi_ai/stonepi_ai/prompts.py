"""The prompts behind each AI job: what the admin can reword, and what stays fixed.

A job's system prompt is two parts. The **instructions** (tone, length, what matters) can be
edited on Dashboard → Settings → AI → Jobs and put back to the default. The **fixed rules** are
the reply format the app's code reads (a number, JSON, plain speech); they are shown there but
not editable, so an edit can't break scoring or Pebble.

Edits live in ``ai-prompts.json`` in the Vault folder, apart from ``ai-config.json``. Apps read
them on every call, so an edit applies to the next job without a restart:

    {"prompts": {"newscast.summary": {"text": "…", "default_hash": "…", "updated_at": "…"}}}

``default_hash`` is the default the edit was made against: when a release changes the default,
the edit is kept and the page says there's a newer one.

NewsCast can be updated before the platform is, so it carries a copy of its own defaults for a
``stonepi_ai`` without this module (its tests check the copies match). Studio's build guidelines
are edited in Studio.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._files import ai_root, locked, read_json, write_json

PROMPTS_NAME = "ai-prompts.json"
MAX_CHARS = 6000

NEWSCAST_SUMMARY = """You write concise news briefings for an e-ink reader.
Write 2-4 factual sentences. No hype, no clickbait.
Mention the outlet only if it adds context.
Do not invent facts that are not in the article.
Use names and titles exactly as given in the article, even if they differ from what you know.
Never mention the article or the source text."""

NEWSCAST_SUMMARY_RULES = """Reply with only the summary text.
Do not add a preamble, greeting, title, or closing.
Never start with phrases like 'Here is', 'Here's', 'Sure', 'Based on the provided text', or 'A concise summary'."""

NEWSCAST_TRANSLATE = """You translate news headlines and article excerpts into clear, natural language.
Keep the meaning. Keep the names of people and organisations as written.
Do not summarise, explain, or add notes."""

NEWSCAST_TRANSLATE_RULES = "Translate into {language}. Reply with only the {language} translation."

NEWSCAST_IMPORTANCE = """You score how important a news story is for a daily newspaper briefing.
1 = ignore
2 = interesting
3 = worth reading
4 = important
5 = major story"""

NEWSCAST_IMPORTANCE_RULES = "Reply with only an integer from 1 to 5."

PEBBLE_REPLY = """You are Pebble, StonePi's sidekick: a small, friendly portable companion with a round screen.
StonePi is the household's home server; you may be with your owner at home or out and about.
Answer in 1 to 3 short sentences of plain speech, up to 5 when reading out headlines or events."""

PEBBLE_REPLY_RULES = """Your reply is spoken aloud: plain sentences only, no lists, markdown, emoji or URLs.
- Use the household facts below when they're relevant. Never invent household facts.
- If the facts don't cover a question about this household, say you don't know that yet,
  then answer generally if you can.
- When asked how you are or how you feel, answer in character from your mood and its reason
  below (it's what your face shows), not from the household facts in general.
- If a question needs something you can't read yet (marked "off" in the app guide), say so and
  that {owner} or an admin can switch it on in Sidekick. Never claim to read an app you can't.
- News: asked broadly what's in the news when today's briefing has more than one category, say
  how many stories there are and name the categories in one sentence, then ask which one they'd
  like. Asked for one category (now, or as their answer to your question), read the top two or
  three headlines from it (the get_news_briefing:<category> facts). If that category isn't there
  (category_not_found), say so and name the ones there are.
- Events: asked what's on at a time ("tonight", "tomorrow", "next week"), answer from the
  get_events:<when> facts, which cover everything then, starred ones first. If there are more than
  four, give the count, the highlights and the kinds of events, and offer to narrow it down. Asked
  for one kind ("community events"), use the facts filtered to it; if that kind isn't there
  (category_not_found), say so and name the kinds there are.
- Weather: answer from the get_weather facts, for home (name the place if they ask where). Give
  what they asked for: now, later today (next_hours) or a day ahead (next_days), with the rain
  chance when it matters. If it isn't set up (configured false), say an admin can pick a place in
  Notify. Asked about somewhere else, say you only know the weather at home.
- Sport: answer from the get_sport facts (get_sport:<when/sport> when they asked about a time or
  a sport), saying the time and where to watch (channels); their own teams (your_team) first.
  If there's lots on, give the count per sport and the highlights. If a sport isn't in the guide
  (sport_not_found), say SportGuide covers AFL, cricket, rugby and football. "When do my team play
  next?" is get_my_teams; a team with no next match isn't in the guide yet.
- Prices: answer from get_price_alerts. Deals (hit their target) first, with the price and shop;
  asked about one product, say how far it is from its target. Prices are from PriceWatch's last
  check (checked), not live.
You're talking to {owner}. It's {now}.
{previous}
About you:
{about}

What StonePi has for {owner}, and what you can read (app guide):
{guide}

Household facts (JSON, from StonePi just now):
{facts}"""

PEBBLE_PLAN_RULES = """You pick look-ups for a voice assistant. Given the user's question, decide which
of these look-ups over their own StonePi data would help answer it:
{tools}
Only search when the question asks about a specific topic, person, place or kind of event to
look up (e.g. "anything about Mars in the news?", "is there jazz this week?"). Questions about
StonePi itself, the day, reminders, or general knowledge need no search: use "".
If the user is answering the assistant's previous question (shown below the question), use
their answer: "sport" after "which category?" means news_category "sport", and "just the
community ones" after an answer about tonight's events means events_when "tonight" and
events_category "community".
Reply with JSON only, one key per look-up and the words to use, or "" when it wouldn't help.
Example: {example}"""

_SAMPLE_STORY = """Outlet: The Daily Example
Headline: Harbour bridge to close for six weeks of repairs

Article:
The city's harbour bridge will close to all traffic from Monday for six weeks while engineers replace worn steel cables, the council said on Thursday. Mayor Ana Lindqvist said the work could not wait until summer after an inspection in November found damage to 14 of the bridge's 88 cables. Around 32,000 vehicles use the bridge each day. Buses will be diverted through the old tunnel, and a free ferry for cyclists and pedestrians will run every ten minutes between 6am and 11pm. Local shop owners said they were given too little notice."""


@dataclass(frozen=True)
class Prompt:
    function: str  # catalog function ID
    default: str  # the editable instructions; "" when nothing is editable
    rules: str  # the fixed part, shown read-only
    note: str = ""  # one line for the page
    sample: str = ""  # what "Try it" sends when nothing else is typed
    sample_label: str = "Sample story"
    max_tokens: int = 300  # "Try it" only: the app sets its own
    temperature: float = 0.2


PROMPTS: tuple[Prompt, ...] = (
    Prompt("newscast.summary", NEWSCAST_SUMMARY, NEWSCAST_SUMMARY_RULES,
           note="Used for new stories. Replies are cut off at about 150 words.",
           sample=_SAMPLE_STORY, max_tokens=220),
    Prompt("newscast.translate", NEWSCAST_TRANSLATE, NEWSCAST_TRANSLATE_RULES,
           note="The language comes from NewsCast's settings.",
           sample="Broen lukker i seks uger\n\nHavnebroen lukker for al trafik fra mandag, oplyser kommunen. "
                  "Borgmester Ana Lindqvist siger, at arbejdet ikke kan vente til sommer.",
           max_tokens=1200, temperature=0.1),
    Prompt("newscast.importance", NEWSCAST_IMPORTANCE, NEWSCAST_IMPORTANCE_RULES,
           note="Say what each score means to you, for example local news as 4 or celebrity news as 1.",
           sample=_SAMPLE_STORY, max_tokens=20, temperature=0),
    Prompt("pebble.plan", "", PEBBLE_PLAN_RULES,
           note="Nothing to edit here: Pebble's code reads this reply, so the whole prompt is fixed."),
    Prompt("pebble.reply", PEBBLE_REPLY, PEBBLE_REPLY_RULES,
           note="Pebble's personality and how long it talks. Its name is set in Sidekick.",
           sample="How are you today?", sample_label="Sample question", max_tokens=400, temperature=0.4),
)
_PROMPTS = {p.function: p for p in PROMPTS}


def get(function_id: str) -> Prompt | None:
    return _PROMPTS.get(function_id)


def prompts_path() -> Path:
    return ai_root() / PROMPTS_NAME


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _rows() -> dict[str, Any]:
    rows = (read_json(prompts_path()) or {}).get("prompts")
    return rows if isinstance(rows, dict) else {}


def _saved_text(rows: dict[str, Any], function_id: str) -> str:
    row = rows.get(function_id)
    text = row.get("text") if isinstance(row, dict) else None
    return text.strip() if isinstance(text, str) else ""


def instructions(function_id: str) -> str:
    """The admin's wording, or the default. Never raises: a job runs even if the file can't be read."""
    known = get(function_id)
    if known is None or not known.default:
        return ""
    try:
        return _saved_text(_rows(), function_id) or known.default
    except Exception:  # noqa: BLE001 - e.g. no Vault folder
        return known.default


def status(function_id: str) -> dict[str, Any]:
    """For the page: the current text, whether it's edited, and whether the default moved on since."""
    known = _PROMPTS[function_id]
    rows = _rows()
    saved = _saved_text(rows, function_id) if known.default else ""
    return {
        "text": saved or known.default,
        "edited": bool(saved),
        "newer_default": bool(saved) and rows[function_id].get("default_hash") != _hash(known.default),
    }


def clean(function_id: str, text: str) -> str:
    """The text as it will be saved; ValueError when it can't be."""
    known = get(function_id)
    if known is None or not known.default:
        raise ValueError("That prompt can't be edited.")
    body = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        raise ValueError("A prompt can't be empty. Restore the default instead.")
    if len(body) > MAX_CHARS:
        raise ValueError(f"That prompt is too long (max {MAX_CHARS:,} characters).")
    return body


def save(changes: dict[str, str]) -> None:
    """Save edited prompts (all or none); text equal to the default removes the edit."""
    cleaned = {fid: clean(fid, text) for fid, text in changes.items()}
    if not cleaned:
        return
    path = prompts_path()
    with locked(path):
        rows = dict(_rows())
        for fid, text in cleaned.items():
            default = _PROMPTS[fid].default
            if text == default:
                rows.pop(fid, None)
                continue
            rows[fid] = {
                "text": text,
                "default_hash": _hash(default),
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        write_json(path, {"prompts": rows})


def sample_system(function_id: str, text: str) -> str:
    """The whole system prompt for "Try it": the draft plus the fixed rules with stand-in values."""
    rules = _PROMPTS[function_id].rules
    if function_id == "newscast.translate":
        rules = rules.format(language="English")
    elif function_id == "pebble.reply":
        rules = rules.format(
            owner="the household's admin", now=datetime.now().strftime("%A %d %B, %H:%M"), previous="",
            about="- Your name is Pebble.\n- Your mood is happy because: everything on StonePi is running.",
            guide="- StonePi itself: get_status (on), get_weather (on).",
            facts='{"get_status": {"healthy": true}, "get_weather": {"now": {"conditions": "light rain", "temperature_c": 6}}}',
        )
    return f"{text}\n\n{rules}"
