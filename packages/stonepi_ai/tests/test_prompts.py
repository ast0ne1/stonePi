"""Editable job prompts: defaults, edits, restore and a newer default."""

from __future__ import annotations

import json

import pytest

from stonepi_ai import catalog, prompts


@pytest.fixture(autouse=True)
def ai_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("STONEPI_AI_DIR", str(tmp_path))
    return tmp_path


def test_every_non_studio_job_has_a_prompt():
    jobs = {f.id for f in catalog.FUNCTIONS if f.app != "studio"}
    assert {p.function for p in prompts.PROMPTS} == jobs


def test_edit_applies_and_default_text_removes_it():
    fid = "newscast.summary"
    assert prompts.instructions(fid) == prompts.NEWSCAST_SUMMARY
    prompts.save({fid: "  Write one line.\r\nIn {braces}.  "})
    assert prompts.instructions(fid) == "Write one line.\nIn {braces}."
    assert prompts.status(fid) == {"text": "Write one line.\nIn {braces}.", "edited": True, "newer_default": False}
    assert prompts.instructions("newscast.importance") == prompts.NEWSCAST_IMPORTANCE
    prompts.save({fid: prompts.NEWSCAST_SUMMARY})
    assert prompts.status(fid)["edited"] is False
    assert json.loads(prompts.prompts_path().read_text())["prompts"] == {}


def test_newer_default_is_flagged_and_the_edit_kept():
    prompts.save({"pebble.reply": "Be brief."})
    data = json.loads(prompts.prompts_path().read_text())
    data["prompts"]["pebble.reply"]["default_hash"] = "older"
    prompts.prompts_path().write_text(json.dumps(data))
    assert prompts.status("pebble.reply") == {"text": "Be brief.", "edited": True, "newer_default": True}


@pytest.mark.parametrize("changes", [{"pebble.plan": "x"}, {"nope": "x"}, {"newscast.summary": "  "},
                                     {"newscast.summary": "x" * (prompts.MAX_CHARS + 1)}])
def test_bad_edit_saves_nothing(changes):
    with pytest.raises(ValueError):
        prompts.save({"newscast.translate": "Fine.", **changes})
    assert not prompts.prompts_path().exists()


@pytest.mark.parametrize("content", ["not json", "[]", '{"prompts": []}', '{"prompts": {"newscast.summary": {"text": 5}}}'])
def test_broken_file_falls_back_to_the_default(content):
    prompts.prompts_path().write_text(content)
    assert prompts.instructions("newscast.summary") == prompts.NEWSCAST_SUMMARY


def test_sample_system_keeps_the_fixed_rules_and_fills_them():
    assert prompts.sample_system("newscast.importance", "Mine {x}").endswith(prompts.NEWSCAST_IMPORTANCE_RULES)
    pebble = prompts.sample_system("pebble.reply", "Mine {x}")
    assert pebble.startswith("Mine {x}") and "{facts}" not in pebble and "light rain" in pebble
    assert "into English" in prompts.sample_system("newscast.translate", "Mine")
