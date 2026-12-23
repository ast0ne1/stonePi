"""Settings → AI (backlog F13): providers, tiers, per-job lists, Gemini's Free question, quota."""

from __future__ import annotations

import json

import pytest

from app import routes
from stonepi_ai import config
from tests.test_recover_password_settings import FakeVault, _client


@pytest.fixture
def ai_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("STONEPI_AI_DIR", str(tmp_path))
    monkeypatch.setattr(routes, "RECOVER_PASSWD_FILE", tmp_path / "recover.passwd")
    return tmp_path


def _keys(monkeypatch, **keys):
    monkeypatch.setattr(config, "secret_for", lambda pid: keys.get(pid, ""))


def test_ai_tab_listed_under_house(monkeypatch, ai_dir):
    html = _client(monkeypatch, FakeVault(), []).get("/settings").text
    assert 'href="/settings?tab=ai"' in html


def test_page_without_providers_says_so(monkeypatch, ai_dir):
    _keys(monkeypatch)
    html = _client(monkeypatch, FakeVault(), []).get("/settings?tab=ai").text
    assert "No AI provider is set up yet" in html
    assert "data-ai-page" in html and 'data-ai-rank="tier:best"' in html
    assert 'data-ai-function="newscast.summary"' in html and 'data-ai-function="studio.game"' in html


def test_gemini_key_asks_free_or_paid(monkeypatch, ai_dir):
    _keys(monkeypatch, gemini="AIza")
    client = _client(monkeypatch, FakeVault(), [])
    assert "Is your Gemini key on the free tier" in client.get("/settings?tab=ai").text
    resp = client.post("/settings/ai", data={"action": "gemini_free:yes"}, follow_redirects=False)
    assert resp.status_code == 303 and "msg=" in resp.headers["location"]
    cfg = config.load()
    assert cfg["providers"]["gemini"]["free_tier"] is True
    assert config.is_free(config.entry_by_id(cfg)["gemini/gemini-3.5-flash-lite"], cfg)
    assert "Is your Gemini key on the free tier" not in client.get("/settings?tab=ai").text


def test_save_state_reorders_tiers_and_overrides_a_job(monkeypatch, ai_dir):
    _keys(monkeypatch, openai="sk", anthropic="sk-ant")
    state = json.loads(json.dumps({k: v for k, v in config.default_config().items() if k in {"models", "tiers"}}))
    state["tiers"]["best"] = ["openai/gpt-4.1", "anthropic/claude-sonnet-5"]
    state["functions"] = {
        "studio.game": {"models": ["anthropic/claude-opus-5"]},
        "newscast.summary": {"tier": "cheap"},  # same as suggested: not stored
        "newscast.importance": {"tier": "standard"},
    }
    resp = _client(monkeypatch, FakeVault(), []).post(
        "/settings/ai", data={"action": "save", "state_json": json.dumps(state)}, follow_redirects=False
    )
    assert resp.status_code == 303 and "msg=" in resp.headers["location"]
    cfg = config.load()
    assert cfg["tiers"]["best"] == ["openai/gpt-4.1", "anthropic/claude-sonnet-5"]
    assert cfg["functions"] == {"studio.game": {"models": ["anthropic/claude-opus-5"]}, "newscast.importance": {"tier": "standard"}}
    assert [m["id"] for m in config.route("studio.game", cfg)] == ["anthropic/claude-opus-5"]


def test_free_model_in_best_shows_warning(monkeypatch, ai_dir):
    _keys(monkeypatch, gemini="AIza")
    cfg = config.default_config()
    cfg["providers"]["gemini"]["free_tier"] = True
    cfg["tiers"]["best"] = ["gemini/gemini-3.5-flash-lite"]
    config.save(cfg)
    html = _client(monkeypatch, FakeVault(), []).get("/settings?tab=ai").text
    assert "is in the Best tier" in html


def test_bad_ollama_url_and_quota_limit(monkeypatch, ai_dir):
    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    resp = client.post("/settings/ai", data={"action": "ollama_url", "ollama_url": "pi.local:11434"}, follow_redirects=False)
    assert "err=" in resp.headers["location"]
    client.post("/settings/ai", data={"action": "ollama_url", "ollama_url": "http://pi.local:11434"})
    assert config.load()["providers"]["ollama"]["base_url"] == "http://pi.local:11434"
    assert config.provider_ready("ollama")
    client.post("/settings/ai", data={"action": "quota", "quota_limit": "500"})
    from stonepi_vault.quota import get_quota

    assert get_quota("llm", root=ai_dir).status()["limit"] == 500


def test_vault_ai_group_has_gemini_and_no_studio_url(monkeypatch, ai_dir):
    html = _client(monkeypatch, FakeVault(), []).get("/settings?tab=vault").text
    assert 'id="vault-GEMINI_API_KEY"' in html
    assert 'id="vault-STUDIO_LLM_BASE_URL"' not in html


def _pem():
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "model-server")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def test_ollama_key_link_is_optional_and_vault_lists_it(monkeypatch, ai_dir):
    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    html = client.get("/settings?tab=ai").text
    assert "Add key (optional) in Vault" in html and "#vault-OLLAMA_API_KEY" in html
    assert 'id="vault-OLLAMA_API_KEY"' in client.get("/settings?tab=vault").text


def test_key_over_plain_http_warns(monkeypatch, ai_dir):
    _keys(monkeypatch, ollama="sgw_abc")
    client = _client(monkeypatch, FakeVault(), [])
    client.post("/settings/ai", data={"action": "ollama_url", "ollama_url": "http://models.lan:8080"})
    html = client.get("/settings?tab=ai").text
    assert "anyone on the network can read it" in html and "Replace key in Vault" in html
    assert "data-ai-cert" not in html  # no certificate panel for http
    client.post("/settings/ai", data={"action": "ollama_url", "ollama_url": "https://models.lan:8080"})
    html = client.get("/settings?tab=ai").text
    assert "anyone on the network can read it" not in html and "data-ai-cert" in html


def test_trust_and_remove_a_certificate(monkeypatch, ai_dir):
    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    client.post("/settings/ai", data={"action": "ollama_url", "ollama_url": "https://models.lan:8080"})
    resp = client.post("/settings/ai", data={"action": "ollama_cert", "ollama_tls_cert": "nonsense"}, follow_redirects=False)
    assert "err=" in resp.headers["location"] and config.load()["providers"]["ollama"]["tls_cert"] == ""
    pem = _pem()
    resp = client.post("/settings/ai", data={"action": "ollama_cert", "ollama_tls_cert": pem}, follow_redirects=False)
    assert "msg=Certificate+trusted" in resp.headers["location"] or "Certificate%20trusted" in resp.headers["location"]
    saved = config.load()["providers"]["ollama"]["tls_cert"]
    assert saved.strip() == pem.strip()
    html = client.get("/settings?tab=ai").text
    assert config.cert_fingerprint(saved) in html and 'value="ollama_cert:remove"' in html
    # Saving the URL or the model lists keeps the certificate.
    client.post("/settings/ai", data={"action": "ollama_url", "ollama_url": "https://models.lan:8080"})
    assert config.load()["providers"]["ollama"]["tls_cert"] == saved
    client.post("/settings/ai", data={"action": "ollama_cert:remove"})
    assert config.load()["providers"]["ollama"]["tls_cert"] == ""


def test_fetch_certificate_api_needs_https(monkeypatch, ai_dir):
    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    resp = client.get("/api/settings/ai/ollama-cert?url=http://models.lan:8080")
    assert resp.status_code == 400 and "https" in resp.json()["error"]


def test_ollama_status_line_api(monkeypatch, ai_dir):
    import stonepi_ai.client as ai_client

    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    assert "data-ai-server-status" not in client.get("/settings?tab=ai").text  # no URL yet
    client.post("/settings/ai", data={"action": "ollama_url", "ollama_url": "http://models.lan:8080"})
    assert "data-ai-server-status" in client.get("/settings?tab=ai").text
    monkeypatch.setattr(ai_client, "server_status", lambda: {"ok": True, "running": 0, "waiting": 2, "loaded": ["qwen3.5:4b"]})
    assert client.get("/api/settings/ai/ollama-status").json()["status"]["waiting"] == 2

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(ai_client, "server_status", boom)
    assert client.get("/api/settings/ai/ollama-status").json() == {"ok": True, "status": None}


def test_pebble_plan_is_listed_with_pebble(monkeypatch, ai_dir):
    _keys(monkeypatch)
    html = _client(monkeypatch, FakeVault(), []).get("/settings?tab=ai").text
    assert 'data-ai-function="pebble.plan"' in html and 'data-ai-function="pebble.reply"' in html


def test_model_label_cannot_close_the_script_block(monkeypatch, ai_dir):
    _keys(monkeypatch, openai="sk")
    cfg = config.default_config()
    cfg["models"].append(config.model_entry("openai", "gpt-x", label="</script><img src=x onerror=alert(1)>"))
    config.save(cfg)
    html = _client(monkeypatch, FakeVault(), []).get("/settings?tab=ai").text
    assert "</script><img" not in html


# -- prompts (F34) ------------------------------------------------------------------------------


def _save_prompts(client, edits, **form):
    state = {k: v for k, v in config.default_config().items() if k in {"models", "tiers"}}
    data = {"action": "save", "state_json": json.dumps({**state, "functions": {}, "prompts": edits}), **form}
    return client.post("/settings/ai", data=data, follow_redirects=False)


def test_prompts_are_shown_with_their_fixed_rules(monkeypatch, ai_dir):
    _keys(monkeypatch)
    html = _client(monkeypatch, FakeVault(), []).get("/settings?tab=ai").text
    assert 'data-ai-prompt="newscast.summary"' in html and "Never mention the article or the source text." in html
    assert "Reply with only an integer from 1 to 5." in html
    # Pebble's planner is shown but can't be edited; Studio's prompts are edited in Studio.
    assert 'data-ai-prompt="pebble.plan"' in html and 'id="ai-prompt-pebble.plan"' not in html
    assert "settings?tab=prompts&amp;prompt=kind_game" in html


def test_save_and_restore_a_prompt(monkeypatch, ai_dir):
    from stonepi_ai import prompts

    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    resp = _save_prompts(client, {"newscast.summary": "One line. </textarea><b>x"})
    assert "msg=" in resp.headers["location"]
    assert prompts.instructions("newscast.summary") == "One line. </textarea><b>x"
    assert "</textarea><b>x" not in client.get("/settings?tab=ai").text
    _save_prompts(client, {})  # saving something else keeps the edit
    assert prompts.status("newscast.summary")["edited"]
    _save_prompts(client, {"newscast.summary": prompts.NEWSCAST_SUMMARY})
    assert not prompts.status("newscast.summary")["edited"]


def test_refused_prompt_saves_nothing_else(monkeypatch, ai_dir):
    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    for edits in ({"newscast.summary": " "}, {"pebble.plan": "x"}, {"newscast.summary": "x" * 6001}):
        assert "err=" in _save_prompts(client, edits).headers["location"]
    assert not config.exists()


def test_saving_returns_to_the_same_tab(monkeypatch, ai_dir):
    _keys(monkeypatch)
    client = _client(monkeypatch, FakeVault(), [])
    assert "view=order" in _save_prompts(client, {}, view="order").headers["location"]
    assert "view=jobs&" in _save_prompts(client, {}, view="//evil").headers["location"]
    html = client.get("/settings?tab=ai&view=order").text
    assert 'data-ai-view="jobs" hidden' in html and 'data-ai-view="order">' in html


def test_try_prompt_uses_the_draft_and_saves_nothing(monkeypatch, ai_dir):
    import httpx
    import stonepi_ai.client as ai_client
    from stonepi_ai import prompts

    _keys(monkeypatch, openai="sk")
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": " 5 "}, "finish_reason": "stop"}]})

    monkeypatch.setattr(ai_client, "_transport", httpx.MockTransport(handler))
    client = _client(monkeypatch, FakeVault(), [])
    form = {"function": "newscast.importance", "text": "Bridges are 5.", "sample": "A bridge"}
    body = client.post("/api/settings/ai/try-prompt", data=form).json()
    assert body["ok"] and body["text"] == "5" and body["model"]
    assert sent[0]["messages"][0]["content"] == "Bridges are 5.\n\n" + prompts.NEWSCAST_IMPORTANCE_RULES
    assert not prompts.prompts_path().exists()
    for bad in ({**form, "sample": ""}, {**form, "text": ""}, {**form, "function": "pebble.plan"}):
        assert client.post("/api/settings/ai/try-prompt", data=bad).status_code == 400


def test_try_prompt_without_a_model_says_so(monkeypatch, ai_dir):
    _keys(monkeypatch)
    resp = _client(monkeypatch, FakeVault(), []).post(
        "/api/settings/ai/try-prompt", data={"function": "newscast.summary", "text": "x", "sample": "y"})
    assert resp.status_code == 400 and "No AI model" in resp.json()["error"]
