"""Centre de pilotage IA (FINAL99 P12-08, docs/AI_GATEWAY.md) : état réel, lecture seule, droits et isolation.

Le statut vient de l'état réel du connecteur (réglages et coupe-circuit du processus) ; rien n'est présenté
comme opérationnel sans échange réussi. Un serveur HTTP local tient le rôle de la passerelle quand elle est
activée :
aucun échange réel n'est prouvé ici.
"""

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.authz.matrix import load_matrix
from app.copilot.ai_status import gateway_status
from app.core import ai_gateway
from app.core.ai_gateway import BreakerState, GatewayState, GatewayUnavailable, complete
from app.core.config import get_settings
from tests.conftest import API, Api
from tests.test_ai_gateway import KEY, Stub, _settings, stub  # noqa: F401  (fixture stub)
from tests.test_assignment import World, w  # noqa: F401  (fixture w)

URL = f"{API}/ai/status"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
STATUSES = {"ACTIVE", "DISABLED", "BUSY", "UNAVAILABLE", "BLOCKED", "NOT_QUALIFIED"}


def _state(enabled: bool = True, *, in_progress: bool = False, **breaker: Any) -> GatewayState:
    values: dict[str, Any] = {
        "open_remaining_s": 0,
        "paused_reason": None,
        "paused_remaining_s": 0,
        "consecutive_failures": 0,
        "last_outcome": None,
        **breaker,
    }
    return GatewayState(
        enabled=enabled, configured=enabled, breaker=BreakerState(**values), call_in_progress=in_progress
    )


def test_permission_is_limited_to_direction_and_tenant_admin() -> None:
    spec = load_matrix().permissions["supervision.ai.read"]
    assert set(spec.grants) == {"DIRECTION", "TENANT_ADMIN"}
    assert spec.kind == "read" and not spec.site_bound


def test_default_state_is_disabled_and_never_operational(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
    stub: Stub,  # noqa: F811
) -> None:
    body = client.get(URL, headers=api.user(w.t, "DIRECTION").headers).json()
    gateway = body["gateway"]
    assert gateway["status"] == "DISABLED" and gateway["enabled"] is False
    assert gateway["qualified"] is False and gateway["last_outcome"] is None
    assert gateway["breaker_open"] is False and gateway["call_in_progress"] is False
    features = {f["code"]: f for f in body["features"]}
    assert set(features) == {"QUALITY_SUMMARY", "COPILOT_EXPLANATION", "COPILOT_FREE_TEXT"}
    # Aujourd'hui : tout DISABLED ou NOT_QUALIFIED, rien d'ACTIVE.
    assert {f["status"] for f in body["features"]} <= {"DISABLED", "NOT_QUALIFIED"}
    assert features["QUALITY_SUMMARY"]["status"] == features["COPILOT_EXPLANATION"]["status"] == "DISABLED"
    assert features["COPILOT_FREE_TEXT"]["status"] == "NOT_QUALIFIED"
    assert features["COPILOT_FREE_TEXT"]["route"] is None and features["COPILOT_FREE_TEXT"]["link"] is None
    measures = {m["code"]: m for m in body["measures"]}
    # Seul compteur réel : les échecs consécutifs du coupe-circuit ; le reste est « non mesuré », jamais zéro.
    assert measures["CONSECUTIVE_FAILURES"] == {
        **measures["CONSECUTIVE_FAILURES"],
        "value": 0,
        "measured": True,
    }
    for code in ("CALLS", "LATENCY", "REJECTED_TEXTS", "TOKENS"):
        assert measures[code]["value"] is None and measures[code]["measured"] is False, code
    assert body["limits"]
    assert stub.calls == []  # la lecture ne contacte jamais la passerelle


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (_state(False, last_outcome="OK"), "DISABLED"),
        (_state(), "NOT_QUALIFIED"),
        (_state(last_outcome="OK"), "ACTIVE"),
        (_state(last_outcome="OK", open_remaining_s=30, consecutive_failures=3), "UNAVAILABLE"),
        (_state(last_outcome="OK", paused_reason="BUSY", paused_remaining_s=10), "BUSY"),
        (_state(last_outcome="OK", paused_reason="UNAVAILABLE", paused_remaining_s=10), "UNAVAILABLE"),
        (_state(last_outcome="OK", in_progress=True), "BUSY"),
        (_state(last_outcome="REFUSED"), "BLOCKED"),
        (_state(last_outcome="BUSY"), "BUSY"),
        (_state(last_outcome="UNAVAILABLE", consecutive_failures=1), "UNAVAILABLE"),
        (_state(last_outcome="INVALID_RESPONSE"), "UNAVAILABLE"),
    ],
)
def test_status_is_derived_from_the_real_state(state: GatewayState, expected: str) -> None:
    status, reason = gateway_status(state)
    assert status == expected and status in STATUSES and reason


def test_enabled_gateway_follows_real_exchanges(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
    stub: Stub,  # noqa: F811
) -> None:
    direction = api.user(w.t, "DIRECTION")
    settings = _settings(stub.url)
    client.app.dependency_overrides[get_settings] = lambda: settings  # type: ignore[attr-defined]
    try:
        untested = client.get(URL, headers=direction.headers).json()
        complete(settings, "constats")
        after_ok = client.get(URL, headers=direction.headers).json()
        stub.status = 401
        with pytest.raises(GatewayUnavailable):
            complete(settings, "constats")
        refused = client.get(URL, headers=direction.headers).json()
        stub.status = 503
        for _ in range(ai_gateway.FAILURE_THRESHOLD):
            with pytest.raises(GatewayUnavailable):
                complete(settings, "constats")
        opened = client.get(URL, headers=direction.headers).json()
    finally:
        client.app.dependency_overrides.pop(get_settings)  # type: ignore[attr-defined]
    # Activée sans échange constaté : jamais présentée comme opérationnelle.
    assert untested["gateway"]["status"] == "NOT_QUALIFIED" and untested["gateway"]["configured"] is True
    assert after_ok["gateway"]["status"] == "ACTIVE" and after_ok["gateway"]["last_outcome"] == "OK"
    assert refused["gateway"]["status"] == "BLOCKED"
    assert opened["gateway"]["status"] == "UNAVAILABLE" and opened["gateway"]["breaker_open"] is True
    assert opened["gateway"]["breaker_open_remaining_s"] > 0
    failures = {m["code"]: m["value"] for m in opened["measures"]}["CONSECUTIVE_FAILURES"]
    assert failures >= ai_gateway.FAILURE_THRESHOLD
    features = {f["code"]: f["status"] for f in opened["features"]}
    assert features == {
        "QUALITY_SUMMARY": "UNAVAILABLE",
        "COPILOT_EXPLANATION": "UNAVAILABLE",
        "COPILOT_FREE_TEXT": "NOT_QUALIFIED",
    }
    # Ni adresse ni clé dans la réponse.
    for body in (untested, after_ok, refused, opened):
        text = str(body)
        assert stub.url not in text and KEY not in text


@pytest.mark.parametrize(
    "role",
    [
        "OPS_MANAGER",
        "DISPATCHER",
        "HR",
        "WORKSHOP_CHIEF",
        "FUEL_MANAGER",
        "HSE",
        "FINANCE",
        "AUDITOR",
        "DRIVER",
    ],
)
def test_other_roles_are_refused(client: TestClient, api: Api, w: World, role: str) -> None:  # noqa: F811
    scope, site = ("SITE", "S1") if role in {"DISPATCHER", "DRIVER"} else ("TENANT", None)
    account = api.user(w.t, role, scope, site)
    resp = client.get(URL, headers=account.headers)
    assert resp.status_code == 403 and resp.json()["code"] == "PERMISSION_DENIED", role


def test_platform_admin_and_anonymous_are_refused(client: TestClient, api: Api) -> None:
    assert client.get(URL, headers=api.platform()).status_code == 403
    assert client.get(URL).status_code == 401


def test_status_carries_no_tenant_data_and_is_identical_across_tenants(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
) -> None:
    other = api.tenant()
    ours = client.get(URL, headers=api.user(w.t, "DIRECTION").headers).json()
    theirs = client.get(URL, headers=other.admin.headers).json()
    for body in (ours, theirs):
        body.pop("generated_at")
    assert ours == theirs
    text = str(ours)
    assert not UUID_RE.findall(text) and "@" not in text
    for tenant in (w.t, other):
        assert tenant.code not in text and str(tenant.tenant_id) not in text


@pytest.mark.parametrize(
    "params", [{"tenant_id": "00000000-0000-0000-0000-000000000001"}, {"enable": "true"}]
)
def test_unknown_parameters_are_rejected(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
    params: dict[str, str],
) -> None:
    resp = client.get(URL, headers=api.user(w.t, "DIRECTION").headers, params=params)
    assert resp.status_code == 422, resp.text
