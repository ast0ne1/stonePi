"""NewsCast's job prompts: the admin's wording is used, the reply format stays, defaults match."""

from __future__ import annotations

import sys

from stonepi_ai import prompts

from app.services import ai, catchup, importance, summarize, translate
from tests.ai_helpers import platform_ai

ON = ai.AiSettings(True, True, True, True, True)


def _system(sent):
    return sent[-1]["messages"][0]["content"]


def test_built_in_defaults_match_the_platform_ones():
    assert summarize.INSTRUCTIONS == prompts.NEWSCAST_SUMMARY and summarize.RULES == prompts.NEWSCAST_SUMMARY_RULES
    assert translate.INSTRUCTIONS == prompts.NEWSCAST_TRANSLATE and translate.RULES == prompts.NEWSCAST_TRANSLATE_RULES
    assert importance.INSTRUCTIONS == prompts.NEWSCAST_IMPORTANCE and importance.RULES == prompts.NEWSCAST_IMPORTANCE_RULES


def test_summary_prompt_keeps_names_and_never_mentions_the_source(monkeypatch):
    sent = platform_ai(monkeypatch, "The bridge closes on Monday.")
    summarize.summarize_story("Bridge", "Text " * 200, "BBC", ai=ON)
    assert "Use names and titles exactly as given" in _system(sent) and "Never mention the article" in _system(sent)
    assert "Source text:" not in sent[-1]["messages"][1]["content"]


def test_edited_prompts_are_used_with_the_fixed_format(monkeypatch):
    sent = platform_ai(monkeypatch, "4")
    prompts.save({"newscast.summary": "Write like a {pirate}.", "newscast.importance": "Local news is 5.",
                  "newscast.translate": "Be formal."})
    summarize.summarize_story("Bridge", "Text " * 200, "BBC", ai=ON)
    assert _system(sent) == f"Write like a {{pirate}}.\n\n{summarize.RULES}"
    assert importance.score_story("Bridge", "Text", ai=ON)[0] == 4
    assert _system(sent) == f"Local news is 5.\n\n{importance.RULES}"
    assert "major story" not in sent[-1]["messages"][1]["content"]  # no second scale to argue with the edit
    assert translate.llm_system_prompt("es").startswith("Be formal.") and "Spanish" in translate.llm_system_prompt("es")


def test_catchup_uses_the_edited_prompt_and_asks_for_a_list(monkeypatch):
    prompts.save({"newscast.summary": "Write like a pirate."})
    seen = {}

    def ask(function, system, prompt, max_tokens):
        seen["system"] = system
        raise ValueError("stop here")

    monkeypatch.setattr(catchup, "_ask", ask)
    try:
        catchup._redo_summaries([])
    except ValueError:
        pass
    assert seen["system"].startswith("Write like a pirate.") and "JSON array" in seen["system"]


def test_older_platform_without_prompts_uses_the_built_in_default(monkeypatch):
    import stonepi_ai

    monkeypatch.delattr(stonepi_ai, "prompts")
    monkeypatch.setitem(sys.modules, "stonepi_ai.prompts", None)
    assert ai.instructions(ai.FN_SUMMARY, "built in") == "built in"
