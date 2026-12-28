"""Passerelle IA (P06-D) : coupée par défaut, pannes sans effet sur l'utilisateur, aucune donnée identifiante.

Un serveur HTTP local tient le rôle de la passerelle : ces essais ne prouvent aucun échange réel avec elle.
"""

import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core import ai_gateway
from app.core.ai_gateway import Breaker, Completion, GatewayUnavailable, complete
from app.core.config import Settings, get_settings
from app.core.db import get_engine
from app.core.logging import JsonFormatter
from app.core.request_context import RequestMeta, set_request_meta
from app.data_quality import summary as summary_module
from app.data_quality.schemas import QualityCheck, QualityReport
from app.data_quality.summary import is_faithful
from tests.conftest import API, Api
from tests.test_data_quality import _vehicle

KEY = "x" * 40
URL = f"{API}/data-quality/summary"
# Réponse 200 réelle de `POST /v1/chat` (ChatResponse, dsig-ai-gateway@1f6b630).
GOOD = {
    "model": "modele-fictif",
    "text": "Un engin est à revoir.",
    "request_id": "r1",
    "usage": {"prompt_tokens": 10, "completion_tokens": 8, "duration_ms": 900},
}
# Identifiant de corrélation accepté par la passerelle (app/gateway/main.py, `_CORRELATION`).
CORRELATION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$")


def envelope(code: str) -> bytes:
    """Enveloppe d'erreur réelle de la passerelle : `{"error": {"code", "message", "request_id"}}`."""
    error = {"code": code, "message": code.replace("_", " "), "request_id": "r1"}
    return json.dumps({"error": error}).encode()


class Stub:
    """Imite `POST /v1/chat` : contrôles d'entrée de la passerelle réelle, puis réponse scénarisée."""

    def __init__(self) -> None:
        self.status, self.body, self.headers = 200, json.dumps(GOOD).encode(), {}  # type: ignore[var-annotated]
        self.delay = 0.0
        self.trickle = 0.0
        self.calls: list[tuple[str, str | None, dict[str, Any]]] = []
        self.request_ids: list[str | None] = []
        self.on_call: Callable[[], None] = lambda: None
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status: int, body: bytes, headers: dict[str, str]) -> None:
                try:
                    self.send_response(status)
                    for name, value in headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if stub.trickle:
                        for byte in body:
                            self.wfile.write(bytes([byte]))
                            self.wfile.flush()
                            time.sleep(stub.trickle)
                    else:
                        self.wfile.write(body)
                except OSError:
                    pass  # client parti après son délai

            def _contract_error(self, raw: bytes) -> tuple[int, bytes, dict[str, str]] | None:
                # Ordre de la passerelle : taille du corps (middleware), clé (dépendance), puis schéma.
                length = self.headers.get("Content-Length")
                if length is None or int(length) > 32_768:
                    return 413, envelope("body_size"), {}
                auth = self.headers.get("Authorization") or ""
                if auth != f"Bearer {KEY}":
                    return 401, envelope("unauthorized"), {"WWW-Authenticate": "Bearer"}
                try:
                    body = json.loads(raw)
                except ValueError:
                    return 422, envelope("validation_error"), {}
                prompt, tokens = body.get("prompt"), body.get("max_tokens", 128)
                if (
                    set(body) - {"prompt", "max_tokens", "model"}
                    or not isinstance(prompt, str)
                    or not 1 <= len(prompt) <= 6000
                    or not isinstance(tokens, int)
                    or not 1 <= tokens <= 256
                ):
                    return 422, envelope("validation_error"), {}
                return None

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                stub.calls.append((self.path, self.headers["Authorization"], json.loads(raw)))
                stub.request_ids.append(self.headers.get("X-Request-ID"))
                stub.on_call()
                time.sleep(stub.delay)
                refused = self._contract_error(raw)
                if refused is not None:
                    self._send(*refused)
                    return
                self._send(stub.status, stub.body, {"Content-Type": "application/json", **stub.headers})

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[Stub]:
    monkeypatch.setattr(ai_gateway, "breaker", Breaker())
    server = Stub()
    yield server
    server.server.shutdown()
    server.server.server_close()


def _settings(url: str, **extra: object) -> Settings:
    values = {"ai_gateway_enabled": True, "ai_gateway_url": url, "ai_gateway_api_key": KEY, **extra}
    return Settings(**values)  # type: ignore[arg-type]


def _reason(settings: Settings) -> str:
    return _reason_for(settings, "constats")


def _reason_for(settings: Settings, prompt: str) -> str:
    with pytest.raises(GatewayUnavailable) as caught:
        complete(settings, prompt)
    return caught.value.reason


def test_disabled_by_default_and_never_contacted(stub: Stub) -> None:
    assert Settings().ai_gateway_enabled is False
    assert _reason(_settings(stub.url, ai_gateway_enabled=False)) == "DISABLED"
    assert stub.calls == []


@pytest.mark.parametrize(
    "extra",
    [
        {"ai_gateway_url": ""},
        {"ai_gateway_url": "http://passerelle.exemple.com"},
        {"ai_gateway_url": "http://8.8.8.8:8000"},
        {"ai_gateway_url": "ftp://passerelle"},
        {"ai_gateway_url": "https://cle@passerelle.exemple.com"},
        {"ai_gateway_api_key": ""},
        {"ai_gateway_api_key": "courte"},
    ],
)
def test_unsafe_configuration_is_refused_at_startup(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _settings("http://passerelle:8000", **extra)


def test_request_follows_the_gateway_contract(stub: Stub) -> None:
    answer = complete(_settings(stub.url), "constats")
    assert (answer.text, answer.model) == ("Un engin est à revoir.", "modele-fictif")
    # La passerelle refuse tout champ inconnu : la société n'est jamais envoyée, elle est déduite de la clé.
    assert stub.calls == [("/v1/chat", f"Bearer {KEY}", {"prompt": "constats", "max_tokens": 256})]


def test_request_id_is_random_and_carries_nothing_from_the_tenant(stub: Stub) -> None:
    settings = _settings(stub.url)
    complete(settings, "constats")
    complete(settings, "constats")
    first, second = stub.request_ids
    assert first is not None and second is not None and first != second
    assert CORRELATION.match(first) and CORRELATION.match(second)


def test_wrong_key_gets_the_real_401(stub: Stub, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="app.ai_gateway")
    with pytest.raises(GatewayUnavailable) as caught:
        complete(_settings(stub.url, ai_gateway_api_key="y" * 40), "constats")
    assert (caught.value.reason, caught.value.status, caught.value.code) == ("REFUSED", 401, "unauthorized")
    assert len(stub.calls) == 1
    # Le journal dit pourquoi, sans la clé ni la demande.
    assert "status=401 code=unauthorized" in caplog.text
    assert "y" * 40 not in caplog.text and "constats" not in caplog.text


@pytest.mark.parametrize(
    "prompt",
    ["", "   ", "é" * 6001, "é" * 6000],
)
def test_out_of_contract_prompt_is_refused_without_a_call(stub: Stub, prompt: str) -> None:
    if len(prompt) == 6000:  # limite exacte : acceptée par la passerelle, et le corps tient sous 32 Kio
        assert complete(_settings(stub.url), prompt).model == "modele-fictif"
        assert len(stub.calls) == 1
        return
    assert _reason_for(_settings(stub.url), prompt) == "REFUSED"
    assert stub.calls == []


@pytest.mark.parametrize("max_tokens", [0, 257])
def test_out_of_contract_max_tokens_is_refused_without_a_call(stub: Stub, max_tokens: int) -> None:
    with pytest.raises(GatewayUnavailable) as caught:
        complete(_settings(stub.url), "constats", max_tokens=max_tokens)
    assert caught.value.reason == "REFUSED"
    assert stub.calls == []


@pytest.mark.parametrize(
    ("status", "code", "reason"),
    [
        (429, "rate_limited", "BUSY"),
        (429, "busy", "BUSY"),
        (429, "quota_exceeded", "BUSY"),
        (503, "no_model_available", "UNAVAILABLE"),
        (503, "quota_unavailable", "UNAVAILABLE"),
    ],
)
def test_retry_after_is_honoured_then_calls_resume(
    stub: Stub, monkeypatch: pytest.MonkeyPatch, status: int, code: str, reason: str
) -> None:
    settings = _settings(stub.url)
    stub.status, stub.body, stub.headers = status, envelope(code), {"Retry-After": "30"}
    assert _reason(settings) == reason
    # Pendant la pause demandée, aucun appel ne part.
    assert _reason(settings) == reason
    assert len(stub.calls) == 1
    later = time.monotonic() + 31
    monkeypatch.setattr(ai_gateway.time, "monotonic", lambda: later)
    stub.status, stub.body, stub.headers = 200, json.dumps(GOOD).encode(), {}
    assert complete(settings, "constats").model == "modele-fictif"
    assert len(stub.calls) == 2


def test_retry_after_is_capped(stub: Stub, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(stub.url)
    stub.status, stub.body, stub.headers = 429, envelope("quota_exceeded"), {"Retry-After": "86400"}
    assert _reason(settings) == "BUSY"
    later = time.monotonic() + ai_gateway.MAX_RETRY_AFTER_S + 1
    monkeypatch.setattr(ai_gateway.time, "monotonic", lambda: later)
    stub.status, stub.body, stub.headers = 200, json.dumps(GOOD).encode(), {}
    assert complete(settings, "constats").model == "modele-fictif"


def test_body_trickled_past_the_deadline_is_abandoned(stub: Stub) -> None:
    stub.trickle = 0.05  # chaque octet arrive avant le délai de lecture, mais pas le tout
    started = time.monotonic()
    assert _reason(_settings(stub.url, ai_gateway_timeout_seconds=0.3)) == "UNAVAILABLE"
    assert time.monotonic() - started < 1.5


@pytest.mark.parametrize(
    ("status", "body", "reason"),
    [
        (429, envelope("quota_exceeded"), "BUSY"),
        (503, envelope("model_unavailable"), "UNAVAILABLE"),
        (500, b"Internal Server Error", "UNAVAILABLE"),
        (403, envelope("forbidden"), "REFUSED"),
        (400, envelope("model_not_allowed"), "REFUSED"),
        (401, b"{}", "REFUSED"),
        (200, b"pas du json", "INVALID_RESPONSE"),
        (200, b"[]", "INVALID_RESPONSE"),
        (200, b'{"model":"m","text":"  "}', "INVALID_RESPONSE"),
        (200, b"x" * (ai_gateway.MAX_RESPONSE_BYTES + 1), "INVALID_RESPONSE"),
    ],
)
def test_each_failure_has_a_reason_and_is_not_retried(
    stub: Stub, status: int, body: bytes, reason: str
) -> None:
    stub.status, stub.body = status, body
    assert _reason(_settings(stub.url)) == reason
    assert len(stub.calls) == 1


def test_redirect_never_carries_the_key_elsewhere(stub: Stub) -> None:
    stub.status, stub.headers = 302, {"Location": f"{stub.url}/ailleurs"}
    assert _reason(_settings(stub.url)) == "REFUSED"
    assert [path for path, _, _ in stub.calls] == ["/v1/chat"]


def test_slow_gateway_is_abandoned(stub: Stub) -> None:
    stub.delay = 1.5
    started = time.monotonic()
    assert _reason(_settings(stub.url, ai_gateway_timeout_seconds=0.2)) == "UNAVAILABLE"
    assert time.monotonic() - started < 1.2


def test_breaker_opens_then_tries_again(stub: Stub, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(stub.url)
    stub.status = 503
    for _ in range(5):
        assert _reason(settings) == "UNAVAILABLE"
    assert len(stub.calls) == ai_gateway.FAILURE_THRESHOLD
    later = time.monotonic() + ai_gateway.COOLDOWN_S + 1
    monkeypatch.setattr(ai_gateway.time, "monotonic", lambda: later)
    stub.status = 200
    assert complete(settings, "constats").model == "modele-fictif"


def test_quota_does_not_open_the_breaker(stub: Stub) -> None:
    stub.status = 429
    for _ in range(5):
        assert _reason(_settings(stub.url)) == "BUSY"
    assert len(stub.calls) == 5


def test_only_one_call_at_a_time(stub: Stub) -> None:
    settings = _settings(stub.url)
    seen: list[str] = []
    stub.on_call = lambda: seen.append(_reason(settings))
    complete(settings, "constats")
    assert seen == ["BUSY"]


@pytest.mark.parametrize(
    ("text", "faithful"),
    [
        ("3 engins sur 1 200 sont à revoir.", True),
        ("3 engins sur 1200 sont à revoir.", True),
        ("25 % des engins sont à revoir.", False),
        ("4 engins sur 1200 sont à revoir.", False),
        ("3 engins sur 1200 sont à", False),
    ],
)
def test_invented_number_or_truncated_text_is_rejected(text: str, faithful: bool) -> None:
    assert is_faithful(text, "engins : 3 à revoir sur 1200") is faithful


def test_summary_is_computed_without_gateway(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _vehicle(client, t, "S1")
    body = client.get(URL, headers=t.admin.headers).json()
    assert (body["source"], body["fallback"], body["model"]) == ("RULES", "DISABLED", None)
    assert "Engins sans charge utile renseignée : 1 à revoir sur 1." in body["text"]
    # L'administrateur ne lit ni pesées, ni missions, ni affectations (contrôles croisés P9-08).
    assert (
        "Contrôles non exécutés faute de droit : pesées saisies à la main, rotations terminées sans pesée "
        "valide, missions terminées sans rotation terminée, engins avec des positions GPS hors affectation."
    ) in body["text"]
    driver = api.user(t, "DRIVER", "SITE", "S1")
    assert client.get(URL, headers=driver.headers).status_code == 403


def test_summary_sends_totals_only_and_releases_the_database(
    client: TestClient, api: Api, stub: Stub
) -> None:
    t = api.tenant()
    vehicle = _vehicle(client, t, "S1")
    fleet_number = client.get(f"{API}/vehicles/{vehicle}", headers=t.admin.headers).json()["fleet_number"]
    held: list[int] = []
    stub.on_call = lambda: held.append(get_engine().pool.checkedout())  # type: ignore[attr-defined]
    client.app.dependency_overrides[get_settings] = lambda: _settings(stub.url)  # type: ignore[attr-defined]
    try:
        before = get_engine().pool.checkedout()  # type: ignore[attr-defined]
        body = client.get(URL, headers=t.admin.headers).json()
        stub.body = json.dumps({**GOOD, "text": "Il y a 99 engins à revoir."}).encode()
        invented = client.get(URL, headers=t.admin.headers).json()
    finally:
        client.app.dependency_overrides.pop(get_settings)  # type: ignore[attr-defined]
    assert (body["source"], body["fallback"]) == ("AI", None)
    assert body["text"].startswith(f"{GOOD['text']} ") and "faute de droit" in body["text"]
    assert (invented["source"], invented["fallback"]) == ("RULES", "UNFAITHFUL")
    assert held == [before, before]
    prompt = stub.calls[0][2]["prompt"]
    assert "engins sans charge utile renseignée : 1 à revoir sur 1" in prompt
    for private in (fleet_number, vehicle, str(t.sites["S1"]), str(t.tenant_id)):
        assert private not in prompt


# --- Exploitation (P11-04) : une ligne structurée par tentative, corrélée, sans contenu ni clé ---


def _attempts(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in _events(caplog, "attempt") if r.name == "app.ai_gateway"]


def _events(caplog: pytest.LogCaptureFixture, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "ai_event", None) == event]


def test_each_attempt_is_one_correlated_line_without_content(
    stub: Stub, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="app.ai_gateway")
    answer = complete(_settings(stub.url), "constats secrets")
    stub.status, stub.body = 503, envelope("model_unavailable")
    assert _reason(_settings(stub.url)) == "UNAVAILABLE"
    ok, failed = _attempts(caplog)
    # Même identifiant que l'en-tête X-Request-ID reçu par la passerelle : corrélation avec son audit.
    assert ok.gateway_request_id == stub.request_ids[0] == answer.request_id  # type: ignore[attr-defined]
    assert failed.gateway_request_id == stub.request_ids[1]  # type: ignore[attr-defined]
    assert (ok.levelname, ok.ai_outcome, ok.ai_status, ok.ai_short_circuit) == (  # type: ignore[attr-defined]
        "INFO",
        "OK",
        200,
        False,
    )
    assert (failed.levelname, failed.ai_outcome, failed.ai_status, failed.ai_code) == (  # type: ignore[attr-defined]
        "WARNING",
        "UNAVAILABLE",
        503,
        "model_unavailable",
    )
    assert isinstance(ok.ai_duration_ms, int) and ok.ai_duration_ms >= 0  # type: ignore[attr-defined]
    for forbidden in (KEY, "constats secrets", str(GOOD["text"])):
        assert forbidden not in caplog.text


def test_disabled_gateway_writes_no_attempt(stub: Stub, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="app.ai_gateway")
    assert _reason(_settings(stub.url, ai_gateway_enabled=False)) == "DISABLED"
    assert _attempts(caplog) == []


def test_breaker_transitions_and_short_circuits_are_traced(
    stub: Stub, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="app.ai_gateway")
    settings = _settings(stub.url)
    stub.status = 503
    for _ in range(ai_gateway.FAILURE_THRESHOLD + 2):
        assert _reason(settings) == "UNAVAILABLE"
    assert len(stub.calls) == ai_gateway.FAILURE_THRESHOLD
    [opened] = _events(caplog, "breaker_open")
    assert (opened.levelname, opened.ai_failures) == ("WARNING", ai_gateway.FAILURE_THRESHOLD)  # type: ignore[attr-defined]
    attempts = _attempts(caplog)
    # Les deux appels retenus par le coupe-circuit sont comptés, sans identifiant puisqu'aucun n'est parti.
    assert [a.ai_short_circuit for a in attempts] == [False, False, False, True, True]  # type: ignore[attr-defined]
    assert {a.gateway_request_id for a in attempts[3:]} == {None}  # type: ignore[attr-defined]
    later = time.monotonic() + ai_gateway.COOLDOWN_S + 1
    monkeypatch.setattr(ai_gateway.time, "monotonic", lambda: later)
    stub.status = 200
    complete(settings, "constats")
    assert len(_events(caplog, "breaker_closed")) == 1


def test_retry_after_pause_is_traced_once(stub: Stub, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="app.ai_gateway")
    settings = _settings(stub.url)
    stub.status, stub.body, stub.headers = 429, envelope("busy"), {"Retry-After": "30"}
    assert _reason(settings) == "BUSY"
    assert _reason(settings) == "BUSY"
    [pause] = _events(caplog, "pause")
    assert (pause.ai_outcome, pause.ai_pause_s) == ("BUSY", 30)  # type: ignore[attr-defined]
    assert [a.ai_short_circuit for a in _attempts(caplog)] == [False, True]  # type: ignore[attr-defined]


def _report() -> QualityReport:
    now = datetime(2026, 12, 18, tzinfo=UTC)
    check = QualityCheck(
        code="VEHICLE_WITHOUT_RATED_PAYLOAD",
        domain="FLEET",
        period_bound=False,
        examined=4,
        status="TO_REVIEW",
        to_review=3,
        examples=[],
        parameters=[],
    )
    return QualityReport(generated_at=now, period_start=now, period_days=7, checks=[check], not_authorized=[])


def test_only_findings_reach_the_model_and_the_rest_is_verbatim(monkeypatch: pytest.MonkeyPatch) -> None:
    """Essai réel du 28-12-2026 : « aucune donnée » devenait « des capteurs n'ont pas de roue »."""
    report = _report()
    base = report.checks[0]
    stale = base.model_copy(update={"code": "VEHICLE_METER_READING_STALE", "status": "CLEAR", "to_review": 0})
    sensor = base.model_copy(
        update={"code": "PHYSICAL_SENSOR_WITHOUT_WHEEL", "status": "NO_DATA", "examined": 0, "to_review": 0}
    )
    report = report.model_copy(update={"checks": [base, stale, sensor]})
    prompts: list[str] = []

    def answer(_settings: object, prompt: str) -> Completion:
        prompts.append(prompt)
        return Completion(text="3 engins sur 4 sont sans charge utile.", model="m", request_id="a" * 32)

    monkeypatch.setattr(summary_module, "complete", answer)
    result = summary_module.summarize(report, _settings("http://passerelle:8000"))
    assert prompts[0].endswith("Constats :\n- engins sans charge utile renseignée : 3 à revoir sur 4")
    assert result.source == "AI"
    assert result.text == (
        "3 engins sur 4 sont sans charge utile. "
        "Aucun écart constaté : engins déjà relevés mais sans nouveau relevé sur la période. "
        "Aucune donnée, sans conclusion possible : capteurs physiques sans roue associée."
    )
    # Sans écart, il n'y a rien à reformuler : aucun appel, texte calculé.
    calm = summary_module.summarize(
        report.model_copy(update={"checks": [stale, sensor]}), _settings("http://passerelle:8000")
    )
    assert (calm.source, calm.fallback, len(prompts)) == ("RULES", None, 1)


def test_rejected_text_falls_back_to_rules_and_is_traced(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="app.ai_gateway")
    invented = Completion(text="Il y a 99 engins à revoir.", model="m", request_id="a" * 32)
    monkeypatch.setattr(summary_module, "complete", lambda *_a, **_k: invented)
    result = summary_module.summarize(_report(), _settings("http://passerelle:8000"))
    # Repli déterministe : le texte calculé, identique d'un appel à l'autre, et la raison explicite.
    assert (result.source, result.fallback, result.model) == ("RULES", "UNFAITHFUL", None)
    assert result.text == "Engins sans charge utile renseignée : 3 à revoir sur 4."
    [rejected] = _events(caplog, "rejected")
    assert (rejected.ai_outcome, rejected.gateway_request_id) == ("UNFAITHFUL", "a" * 32)  # type: ignore[attr-defined]
    assert "99 engins" not in caplog.text


def test_json_line_carries_both_minefleet_and_gateway_ids(
    stub: Stub, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="app.ai_gateway")
    meta = RequestMeta(request_id=uuid.uuid4(), ip_address=None, user_agent=None)
    set_request_meta(meta)
    try:
        complete(_settings(stub.url), "constats")
        [record] = _attempts(caplog)
        line = json.loads(JsonFormatter().format(record))
    finally:
        set_request_meta(None)
    # Une seule ligne relie la requête de l'utilisateur (MineFleet) à la demande reçue par la passerelle.
    assert line["request_id"] == str(meta.request_id)
    assert line["gateway_request_id"] == stub.request_ids[0]
    assert (line["ai_outcome"], line["ai_status"], line["logger"]) == ("OK", 200, "app.ai_gateway")
