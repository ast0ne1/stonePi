"""A shared local model server (an AI gateway in front of Ollama): backlog F23 and B14.

Optional key, job headers, "busy" without a cool-off, caller timeouts that only affect the
call, thinking off for Ollama, pebble.plan, and a pinned self-signed certificate.
"""

from __future__ import annotations

import json

import httpx
import pytest

import stonepi_ai.client as client_mod
from stonepi_ai import AIUnavailable, catalog, complete, config, health
from stonepi_ai.client import candidates

OLLAMA = "ollama/qwen3.5:4b"
_KEYS: dict[str, str] = {}


@pytest.fixture(autouse=True)
def ai_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("STONEPI_AI_DIR", str(tmp_path))
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OLLAMA_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "secret_for", lambda pid: _KEYS.get(pid, ""))
    _KEYS.clear()
    yield tmp_path
    client_mod._transport = None


def _transport(handler):
    calls: list[dict] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        calls.append({"url": str(request.url), "body": body, "headers": dict(request.headers)})
        return handler(request, body)

    client_mod._transport = httpx.MockTransport(wrapped)
    return calls


def _reply(text):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})


def _setup(tiers=None, *, keys=("openai",), url="http://models.lan:8080", cert="", functions=None):
    for pid in keys:
        _KEYS[pid] = f"key-{pid}"
    cfg = config.default_config()
    cfg["providers"]["ollama"]["base_url"] = url
    cfg["providers"]["ollama"]["tls_cert"] = cert
    cfg["models"].append(config.model_entry("ollama", "qwen3.5:4b"))
    cfg["tiers"] = tiers or {"cheap": [OLLAMA, "openai/gpt-4.1-mini"], "standard": [], "best": []}
    cfg["functions"] = functions or {}
    return config.save(cfg)


def _is_gateway(request) -> bool:
    return "models.lan" in str(request.url)


# -- catalog ----------------------------------------------------------------------------


def test_every_function_declares_a_kind_and_pebble_plan_is_split():
    assert all(fn.kind in catalog.KINDS for fn in catalog.FUNCTIONS)
    assert catalog.kind_of("pebble.plan") == catalog.kind_of("pebble.reply") == "interactive"
    assert catalog.kind_of("newscast.summary") == "batch" and catalog.kind_of("studio.game") == "long"
    assert catalog.kind_of("system.test") == "interactive" and catalog.kind_of("newapp.thing") == ""
    ollama = catalog.provider("ollama")
    assert ollama.secret == "OLLAMA_API_KEY" and ollama.secret_optional
    assert not catalog.provider("openai").secret_optional


# -- key, headers, thinking ---------------------------------------------------------------


def test_ollama_without_key_sends_job_headers_and_thinking_off():
    _setup()
    calls = _transport(lambda request, body: _reply("Local summary."))
    result = complete("newscast.summary", prompt="p", max_tokens=100, alert=False)
    assert result.model_id == OLLAMA
    sent = calls[0]
    assert sent["url"] == "http://models.lan:8080/v1/chat/completions"
    assert "authorization" not in sent["headers"]
    assert sent["headers"]["x-stonepi-function"] == "newscast.summary"
    assert sent["headers"]["x-stonepi-class"] == "batch"
    assert sent["headers"]["x-stonepi-tier"] == "cheap"
    assert sent["body"]["reasoning_effort"] == "none"


def test_cloud_providers_get_no_job_headers():
    _setup({"cheap": ["openai/gpt-4.1-mini"], "standard": [], "best": []})
    calls = _transport(lambda request, body: _reply("ok"))
    complete("pebble.reply", prompt="p", alert=False)
    assert not any(h.startswith("x-stonepi-") for h in calls[0]["headers"])
    assert "reasoning_effort" not in calls[0]["body"]


def test_ollama_key_is_sent_on_chat_and_model_list():
    from stonepi_ai.client import list_ollama_models

    _setup(keys=("openai", "ollama"))

    def handler(request, body):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:4b"}]})
        return _reply("ok")

    calls = _transport(handler)
    complete("pebble.plan", prompt="p", alert=False)
    assert calls[0]["headers"]["authorization"] == "Bearer key-ollama"
    assert calls[0]["headers"]["x-stonepi-class"] == "interactive"
    assert list_ollama_models("http://models.lan:8080") == ["qwen3.5:4b"]
    assert calls[1]["headers"]["authorization"] == "Bearer key-ollama"


def test_model_list_never_sends_the_key_to_another_url():
    from stonepi_ai.client import list_ollama_models

    _setup(keys=("openai", "ollama"))
    calls = _transport(lambda request, body: httpx.Response(200, json={"models": [{"name": "x"}]}))
    list_ollama_models("https://somewhere-else.example:8080")
    assert "authorization" not in calls[0]["headers"]
    _transport(lambda request, body: httpx.Response(401, json={"error": {"message": "key"}}))
    with pytest.raises(ValueError, match="Save this URL first"):
        list_ollama_models("https://somewhere-else.example:8080")


def test_ollama_generic_refusal_is_retried_without_reasoning_effort():
    _setup()

    def handler(request, body):
        if _is_gateway(request) and "reasoning_effort" in body:
            return httpx.Response(400, json={"error": {"message": "Bad Request"}})
        return _reply("ok")

    calls = _transport(handler)
    assert complete("newscast.summary", prompt="p", alert=False).model_id == OLLAMA
    assert len(calls) == 2 and "reasoning_effort" not in calls[1]["body"]
    # A cloud provider's unrelated 400 is not retried that way.
    health.clear()
    _setup({"cheap": ["gemini/gemini-3.8-flash"], "standard": [], "best": []}, keys=("gemini",))
    calls = _transport(lambda request, body: httpx.Response(400, json={"error": {"message": "Bad Request"}}))
    with pytest.raises(AIUnavailable):
        complete("newscast.summary", prompt="p", alert=False)
    assert len(calls) == 1


def test_model_list_says_when_a_key_is_needed():
    from stonepi_ai.client import list_ollama_models

    _setup()
    _transport(lambda request, body: httpx.Response(401, json={"error": {"message": "Missing gateway API key."}}))
    with pytest.raises(ValueError, match="OLLAMA_API_KEY"):
        list_ollama_models("http://models.lan:8080")


def test_test_button_sends_system_test_as_interactive():
    from stonepi_ai.client import test_model

    _setup()
    calls = _transport(lambda request, body: _reply("ready"))
    assert test_model(OLLAMA).text == "ready"
    assert calls[0]["headers"]["x-stonepi-function"] == "system.test"
    assert calls[0]["headers"]["x-stonepi-class"] == "interactive"
    assert "x-stonepi-tier" not in calls[0]["headers"]


def test_server_refusing_reasoning_effort_is_retried_without_it():
    _setup()

    def handler(request, body):
        if "reasoning_effort" in body:
            return httpx.Response(400, json={"error": {"message": "unknown field: reasoning_effort is not supported by this model",
                                                       "type": "invalid_request_error"}})
        return _reply("ready")

    calls = _transport(handler)
    assert complete("newscast.summary", prompt="p", alert=False).model_id == OLLAMA
    assert len(calls) == 2 and "reasoning_effort" not in calls[1]["body"]
    assert health.cooling_until(OLLAMA) is None  # our request, not a missing model


def test_server_status_reads_a_gateways_health_and_ignores_plain_ollama():
    from stonepi_ai.client import server_status

    _setup(keys=("openai", "ollama"))
    health_body = {"status": "ok", "ollama": True, "loaded_models": ["qwen3.5:4b"],
                   "queue": {"running": 1, "waiting": 3, "concurrency": 1}}
    calls = _transport(lambda request, body: httpx.Response(200, json=health_body))
    assert server_status() == {"ok": True, "running": 1, "waiting": 3, "loaded": ["qwen3.5:4b"]}
    assert calls[0]["url"] == "http://models.lan:8080/health"
    assert calls[0]["headers"]["authorization"] == "Bearer key-ollama"
    # The gateway is up but Ollama behind it isn't.
    _transport(lambda request, body: httpx.Response(503, json={**health_body, "status": "degraded", "ollama": False}))
    assert server_status()["ok"] is False
    # Plain Ollama: no /health (404), or JSON without a queue: nothing to show.
    _transport(lambda request, body: httpx.Response(404, text="404 page not found"))
    assert server_status() is None
    _transport(lambda request, body: httpx.Response(200, json={"status": "ok"}))
    assert server_status() is None

    def down(request, body):
        raise httpx.ConnectError("refused", request=request)

    _transport(down)
    assert server_status() is None


def test_server_status_without_a_url_is_none():
    from stonepi_ai.client import server_status

    _setup(url="")
    assert server_status() is None


def test_ollama_label_says_compatible_servers_work():
    assert catalog.provider("ollama").label == "Ollama (or compatible server)"


# -- shared allowance ---------------------------------------------------------------------------


def test_local_calls_do_not_count_toward_the_shared_allowance(ai_dir):
    from stonepi_vault.quota import get_quota

    from stonepi_ai.client import test_model

    _setup()
    _transport(_busy)  # the gateway turns the first job away, the cloud answers it
    complete("newscast.summary", prompt="p", alert=False)
    _transport(lambda request, body: _reply("ready"))
    complete("newscast.summary", prompt="p", alert=False)  # answered locally
    test_model(OLLAMA)
    status = get_quota("llm", root=ai_dir).status()
    assert status["by_use"] == {"newscast/summary": 1}  # only the cloud fall-over counted
    # A used-up allowance doesn't stop local jobs; cloud ones are refused as before.
    get_quota("llm", root=ai_dir).set_limit(1)
    assert complete("newscast.summary", prompt="p", alert=False).model_id == OLLAMA
    _setup({"cheap": ["openai/gpt-4.1-mini"], "standard": [], "best": []})
    with pytest.raises(AIUnavailable) as err:
        complete("newscast.summary", prompt="p", alert=False)
    assert err.value.reason == "quota"


# -- what cools a model off -----------------------------------------------------------------


def test_gateway_401_cools_the_model_as_auth():
    _setup()
    _transport(lambda request, body: httpx.Response(401, json={"error": {
        "message": "Missing gateway API key.", "type": "authentication_error", "code": "invalid_api_key"}})
        if _is_gateway(request) else _reply("ok"))
    assert complete("newscast.summary", prompt="p", alert=False).model_id == "openai/gpt-4.1-mini"
    assert health.snapshot()["models"][OLLAMA]["kind"] == "auth"


def _busy(request, body):
    if _is_gateway(request):
        return httpx.Response(429, headers={"Retry-After": "12"}, json={"error": {
            "message": "Gateway busy: about 40s of work queued ahead. Retry in 12s.",
            "type": "rate_limit_error", "code": "gateway_busy"}})
    return _reply("Cloud summary.")


def test_gateway_busy_falls_over_without_cooling_the_model():
    _setup()
    _transport(_busy)
    assert complete("newscast.summary", prompt="p", alert=False).model_id == "openai/gpt-4.1-mini"
    assert health.cooling_until(OLLAMA) is None
    assert OLLAMA not in health.snapshot().get("models", {})
    # Another job still tries the gateway first.
    assert [m["id"] for m in candidates("pebble.reply")][0] == OLLAMA


def test_gateway_busy_stops_a_batch_caller():
    _setup()
    calls = _transport(_busy)
    with pytest.raises(AIUnavailable) as err:
        complete("newscast.summary", prompt="p", stop_on_rate_limit=True, alert=False)
    assert err.value.reason == "rate_limited" and len(calls) == 1
    assert health.cooling_until(OLLAMA) is None


def test_plain_429_from_a_local_server_still_cools_off():
    _setup()
    _transport(lambda request, body: httpx.Response(429, json={"error": {"message": "slow down"}})
               if _is_gateway(request) else _reply("ok"))
    complete("newscast.summary", prompt="p", alert=False)
    assert health.snapshot()["models"][OLLAMA]["kind"] == "rate_limit"


def test_callers_short_timeout_does_not_bench_the_model_for_everyone():
    _setup()

    def handler(request, body):
        if _is_gateway(request):
            raise httpx.ReadTimeout("slow", request=request)
        return _reply("Cloud answer.")

    _transport(handler)
    short = httpx.Timeout(6.0, connect=3.0)
    assert complete("pebble.plan", prompt="p", timeout=short, alert=False).model_id == "openai/gpt-4.1-mini"
    assert health.cooling_until(OLLAMA) is None  # B14: this call only
    # At the package's own default timeout the server counts as hung: outage for everyone.
    complete("newscast.summary", prompt="p", alert=False)
    assert health.snapshot()["models"][OLLAMA]["kind"] == "outage"


def test_short_timeout_on_a_cloud_model_is_this_call_only_too():
    _setup({"cheap": ["openai/gpt-4.1-mini", "gemini/gemini-3.5-flash-lite"], "standard": [], "best": []},
           keys=("openai", "gemini"))

    def handler(request, body):
        if "api.openai.com" in str(request.url):
            raise httpx.ReadTimeout("slow", request=request)
        return _reply("ok")

    _transport(handler)
    complete("pebble.plan", prompt="p", timeout=httpx.Timeout(6.0), alert=False)
    assert health.cooling_until("openai/gpt-4.1-mini") is None


def test_no_connection_is_still_an_outage():
    _setup()

    def handler(request, body):
        if _is_gateway(request):
            raise httpx.ConnectError("refused", request=request)
        return _reply("ok")

    _transport(handler)
    complete("pebble.reply", prompt="p", timeout=httpx.Timeout(6.0), alert=False)
    assert health.snapshot()["models"][OLLAMA]["kind"] == "outage"


# -- config -----------------------------------------------------------------------------------


def test_saved_config_gives_pebble_plan_pebble_replys_settings_once(ai_dir):
    old = {
        "version": 2,
        "providers": {"gemini": {"free_tier": True}, "ollama": {"base_url": ""}},
        "models": [{"id": "openai/gpt-4.1-mini", "provider": "openai", "model": "gpt-4.1-mini", "label": "GPT-4.1 mini", "free": None}],
        "tiers": {"cheap": ["openai/gpt-4.1-mini"], "standard": [], "best": []},
        "functions": {"pebble.reply": {"models": ["openai/gpt-4.1-mini"]}},
    }
    (ai_dir / "ai-config.json").write_text(json.dumps(old), encoding="utf-8")
    cfg = config.load()
    assert cfg["functions"]["pebble.plan"] == {"models": ["openai/gpt-4.1-mini"]}
    assert cfg["providers"]["ollama"] == {"base_url": "", "tls_cert": ""}
    cfg["functions"].pop("pebble.plan")  # the admin puts it back on its tier
    saved = config.save(cfg)
    assert saved["version"] == 3 and "pebble.plan" not in config.load()["functions"]


def test_long_job_with_a_local_model_first_warns():
    cfg = _setup(functions={"studio.spa": {"models": [OLLAMA, "openai/gpt-4.1"]}})
    assert any("Studio handy apps" in w and "Long builds" in w for w in config.warnings(cfg))
    # Ollama first in the whole Cheap tier sends Studio's guides (a Cheap, long job) local too.
    cfg["functions"] = {}
    assert any("Studio stories and guides" in w for w in config.warnings(config.save(cfg)))
    # The recommended set-up: Ollama first for NewsCast only.
    cfg["tiers"]["cheap"] = ["openai/gpt-4.1-mini", OLLAMA]
    cfg["functions"] = {fid: {"models": [OLLAMA, "openai/gpt-4.1-mini"]}
                        for fid in ("newscast.summary", "newscast.translate", "newscast.importance")}
    assert not any("Long builds" in w for w in config.warnings(config.save(cfg)))


# -- pinned certificate (a self-signed server on the LAN) ------------------------------------


def _self_signed(tmp_path, ip="127.0.0.1"):
    import datetime
    import ipaddress
    import uuid

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ai-gateway")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    stem = uuid.uuid4().hex
    cert_file, key_file = tmp_path / f"{stem}.crt", tmp_path / f"{stem}.key"
    cert_file.write_text(pem)
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return pem, cert_file, key_file


@pytest.fixture
def tls_server(tmp_path):
    import http.server
    import ssl
    import threading

    pem, cert_file, key_file = _self_signed(tmp_path)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("content-length") or 0))
            body = json.dumps({"choices": [{"message": {"content": "over TLS"}, "finish_reason": "stop"}]}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert_file, key_file)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"https://127.0.0.1:{server.server_address[1]}", pem
    server.shutdown()


def test_clean_cert_and_fingerprint(tmp_path):
    pem, _, _ = _self_signed(tmp_path)
    clean = config.clean_cert("  " + pem.replace("\n", "\r\n") + "  ")
    assert clean.startswith("-----BEGIN CERTIFICATE-----") and clean.endswith("-----END CERTIFICATE-----\n")
    assert len(config.cert_fingerprint(clean).split(":")) == 32
    with pytest.raises(ValueError):
        config.clean_cert("not a certificate")
    with pytest.raises(ValueError):
        config.clean_cert(pem + pem)  # one certificate only
    cfg = config.default_config()
    cfg["providers"]["ollama"] = {"base_url": "http://models.lan:8080", "tls_cert": clean}
    assert config.tls_cert_for("ollama", cfg) == ""  # only used for https
    cfg["providers"]["ollama"]["base_url"] = "https://models.lan:8080"
    assert config.tls_cert_for("ollama", cfg) == clean and config.tls_cert_for("openai", cfg) == ""
    # A broken certificate in a saved file is dropped, not fatal.
    assert config.normalize({"providers": {"ollama": {"base_url": "", "tls_cert": "junk"}}})["providers"]["ollama"]["tls_cert"] == ""


def test_pinned_certificate_is_trusted_and_another_is_not(tmp_path, tls_server):
    from stonepi_ai.client import fetch_server_cert

    url, pem = tls_server
    fetched = fetch_server_cert(url)
    assert fetched["fingerprint"] == config.cert_fingerprint(pem)
    _setup({"cheap": [OLLAMA], "standard": [], "best": []}, keys=(), url=url, cert=fetched["pem"])
    result = complete("pebble.reply", prompt="p", alert=False)
    assert result.model_id == OLLAMA and result.text == "over TLS"
    # No certificate pinned: the system store doesn't know a self-signed server either.
    health.clear()
    _setup({"cheap": [OLLAMA], "standard": [], "best": []}, keys=(), url=url, cert="")
    with pytest.raises(AIUnavailable):
        complete("pebble.reply", prompt="p", alert=False)
    assert health.snapshot()["models"][OLLAMA]["kind"] == "auth"
    # A different certificate pinned: not trusted either, and that's a setup problem (auth).
    other, _, _ = _self_signed(tmp_path)
    health.clear()
    _setup({"cheap": [OLLAMA], "standard": [], "best": []}, keys=(), url=url, cert=other)
    with pytest.raises(AIUnavailable):
        complete("pebble.reply", prompt="p", alert=False)
    assert health.snapshot()["models"][OLLAMA]["kind"] == "auth"


def test_certificate_for_another_address_says_so(tls_server):
    url, pem = tls_server
    # The certificate names 127.0.0.1 only; "localhost" reaches the same server.
    by_name = url.replace("127.0.0.1", "localhost")
    _setup({"cheap": [OLLAMA], "standard": [], "best": []}, keys=(), url=by_name, cert=pem)
    with pytest.raises(AIUnavailable):
        complete("pebble.reply", prompt="p", alert=False)
    row = health.snapshot()["models"][OLLAMA]
    assert row["kind"] == "auth" and "doesn't name this address" in row["last_error"]


# -- a server with its own CA (how the AI gateway does it: CA at /cert.pem signs the server) ----


def _ca_and_server_cert(tmp_path, ip="127.0.0.1"):
    import datetime
    import ipaddress
    import uuid

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ai-gateway CA")])
    ca = (
        x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                                     encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (
        x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "model-server")]))
        .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    stem = uuid.uuid4().hex
    cert_file, key_file = tmp_path / f"{stem}.crt", tmp_path / f"{stem}.key"
    cert_file.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return (ca.public_bytes(serialization.Encoding.PEM).decode(), leaf.public_bytes(serialization.Encoding.PEM).decode(),
            cert_file, key_file)


def _serve_tls(cert_file, key_file, published: str | None):
    import http.server
    import ssl
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/cert.pem" and published:
                body = published.encode()
                self.send_response(200)
                self.send_header("content-type", "application/x-pem-file")
            else:
                body = b"not found"
                self.send_response(404)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("content-length") or 0))
            body = json.dumps({"choices": [{"message": {"content": "via CA"}, "finish_reason": "stop"}]}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert_file, key_file)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"https://127.0.0.1:{server.server_address[1]}"


def test_fetch_prefers_the_published_ca_and_it_works(tmp_path):
    from stonepi_ai.client import fetch_server_cert

    ca, leaf, cert_file, key_file = _ca_and_server_cert(tmp_path)
    server, url = _serve_tls(cert_file, key_file, published=ca)
    try:
        fetched = fetch_server_cert(url)
        assert fetched["source"] == "cert.pem" and fetched["problem"] == ""
        assert fetched["fingerprint"] == config.cert_fingerprint(ca)
        _setup({"cheap": [OLLAMA], "standard": [], "best": []}, keys=(), url=url, cert=fetched["pem"])
        assert complete("pebble.reply", prompt="p", alert=False).text == "via CA"
    finally:
        server.shutdown()


def test_pinning_a_ca_signed_server_certificate_works_too(tmp_path):
    from stonepi_ai.client import fetch_server_cert

    ca, leaf, cert_file, key_file = _ca_and_server_cert(tmp_path)
    server, url = _serve_tls(cert_file, key_file, published=None)  # no /cert.pem
    try:
        fetched = fetch_server_cert(url)
        assert fetched["source"] == "handshake" and fetched["problem"] == ""
        assert fetched["fingerprint"] == config.cert_fingerprint(leaf)
        _setup({"cheap": [OLLAMA], "standard": [], "best": []}, keys=(), url=url, cert=fetched["pem"])
        assert complete("pebble.reply", prompt="p", alert=False).text == "via CA"
    finally:
        server.shutdown()


def test_fetch_says_when_the_certificate_wont_work(tmp_path):
    from stonepi_ai.client import fetch_server_cert

    ca, leaf, cert_file, key_file = _ca_and_server_cert(tmp_path)
    other_ca, *_ = _ca_and_server_cert(tmp_path)
    server, url = _serve_tls(cert_file, key_file, published=other_ca)  # publishes the wrong CA
    try:
        assert "doesn't verify" in fetch_server_cert(url)["problem"]
        server2, url2 = _serve_tls(cert_file, key_file, published=ca)
        try:
            # The certificate names 127.0.0.1; "localhost" reaches the same server.
            problem = fetch_server_cert(url2.replace("127.0.0.1", "localhost"))["problem"]
            assert "doesn't name localhost" in problem
        finally:
            server2.shutdown()
    finally:
        server.shutdown()


def test_fetch_server_cert_needs_https():
    from stonepi_ai.client import fetch_server_cert

    with pytest.raises(ValueError, match="https"):
        fetch_server_cert("http://models.lan:8080")
