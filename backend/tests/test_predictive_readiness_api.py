"""GET /maintenance/predictive-readiness (P14-07), PostgreSQL réel : droits, isolation, données fictives.

Diagnostic en lecture seule : aucune probabilité, aucun score de panne, aucune date de panne prévue.
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.seed import _mark_fictitious
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)
from tests.test_predictive_readiness import NOW, _order, _reading, _sql

URL = f"{API}/maintenance/predictive-readiness"
FIELDS = {
    "method_version",
    "status",
    "status_label",
    "model_available",
    "cutoff",
    "history_start",
    "reported_failures",
    "labelled_failures",
    "vehicles_in_scope",
    "active_vehicles",
    "by_symptom",
    "criteria",
    "prerequisites",
    "thresholds_qualification",
}
CRITERION_FIELDS = {"code", "label", "value", "threshold", "unit", "met", "missing_data", "reason"}


def _ago(days: float) -> float:
    """`days` jours avant maintenant, exprimé par rapport au NOW figé des aides de test."""
    return (NOW - (datetime.now(UTC) - timedelta(days=days))) / timedelta(days=1)


def _get(client: TestClient, headers: dict[str, str], **params: str):  # type: ignore[no-untyped-def]
    return client.get(URL, headers=headers, params=params)


@pytest.fixture
def data(client: TestClient, w: World) -> None:  # noqa: F811
    v1, v2 = _vehicle(client, w, "S1"), _vehicle(client, w, "S2")
    _sql(
        w.t,
        [
            _order(w.t, v1, "S1", days_ago=_ago(100)),
            _order(w.t, v1, "S1", days_ago=_ago(-5), status="REQUESTED", diagnosis=None),  # datée du futur
            _order(w.t, v2, "S2", symptom="HYDRAULICS", days_ago=_ago(200)),
            *[_reading(w.t, v1, "S1", _ago(7 * k + 1), 1000 - 50 * k) for k in range(3)],
        ],
    )


def test_authorized_readers_get_criteria_and_never_a_prediction(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
    data: None,
) -> None:
    for role in ("OPS_MANAGER", "DIRECTION", "FINANCE", "AUDITOR", "WORKSHOP_CHIEF"):
        resp = _get(client, api.user(w.t, role).headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert set(body) == FIELDS  # contrat fermé : ni probabilité, ni score, ni date de panne prévue
        assert body["status"] == "PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT" and body["model_available"] is False
        assert body["reported_failures"] == 2 and body["vehicles_in_scope"] == 2  # panne future ignorée
        assert all(set(c) == CRITERION_FIELDS and c["reason"] for c in body["criteria"])
        assert {p["status"] for p in body["prerequisites"]} == {"ABSENT"}
    assert client.post(URL, headers=w.ops.headers).status_code == 405


def test_roles_without_reliability_read_are_refused(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    for headers in (
        w.dispatcher.headers,
        w.hr.headers,
        w.t.admin.headers,
        api.user(w.t, "MECHANIC", "SITE", "S1").headers,
    ):
        assert _get(client, headers).status_code == 403
    assert client.get(URL).status_code == 401


def test_site_scope_and_other_site(client: TestClient, api: Api, w: World, data: None) -> None:  # noqa: F811
    chief = api.user(w.t, "WORKSHOP_CHIEF", "SITE", "S1")
    body = _get(client, chief.headers).json()
    assert body["vehicles_in_scope"] == 1 and body["reported_failures"] == 1
    assert [s["symptom_code"] for s in body["by_symptom"]] == ["ENGINE"]
    assert _get(client, chief.headers, site_id=str(w.t.sites["S2"])).status_code == 404
    s2 = _get(client, w.ops.headers, site_id=str(w.t.sites["S2"])).json()
    assert [s["symptom_code"] for s in s2["by_symptom"]] == ["HYDRAULICS"]


def test_other_tenant_and_absent_data(client: TestClient, api: Api, w: World, data: None) -> None:  # noqa: F811
    other = api.tenant()
    reader = api.user(other, "OPS_MANAGER")
    assert _get(client, reader.headers, site_id=str(w.t.sites["S1"])).status_code == 404
    body = _get(client, reader.headers).json()
    assert body["status"] == "PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT"
    assert body["reported_failures"] == 0 and body["vehicles_in_scope"] == 0
    assert body["history_start"] is None and body["by_symptom"] == []
    criteria = {c["code"]: c for c in body["criteria"]}
    assert not any(c["met"] for c in criteria.values())
    assert criteria["METER_REGULARITY"]["value"] is None  # jamais 0 % inventé


def test_vehicle_moved_to_another_site_keeps_consistent_counters(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
    data: None,
) -> None:
    listed = client.get(
        f"{API}/vehicles", headers=w.ops.headers, params={"site_id": str(w.t.sites["S1"])}
    ).json()
    url = f"{API}/vehicles/{listed['items'][0]['vehicle_id']}"
    etag = client.get(url, headers=w.ops.headers).headers["ETag"]
    moved = client.patch(
        url, headers={**w.ops.headers, "If-Match": etag}, json={"site_id": str(w.t.sites["S2"])}
    )
    assert moved.status_code == 200, moved.text
    body = _get(client, w.ops.headers, site_id=str(w.t.sites["S1"])).json()
    criteria = {c["code"]: c for c in body["criteria"]}
    assert body["vehicles_in_scope"] == 0
    assert "dont 1 absents de la portée actuelle (0 engins)" in criteria["VEHICLES_WITH_LABELS"]["reason"]


def test_plentiful_simulated_data_is_never_counted_as_real(client: TestClient, w: World) -> None:  # noqa: F811
    vehicles = [_vehicle(client, w, "S1") for _ in range(12)]
    _sql(
        w.t,
        [
            *[_order(w.t, vehicles[i % 12], "S1", days_ago=_ago(700 - 11 * i)) for i in range(60)],
            *[_reading(w.t, v, "S1", _ago(7 * k + 1), 1000 - 50 * k) for v in vehicles for k in range(3)],
        ],
    )
    unknown = _get(client, w.ops.headers).json()
    assert {c["code"] for c in unknown["criteria"] if not c["met"]} == {"PROVENANCE"}
    assert unknown["status"] == "PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT"
    _mark_fictitious(w.t.tenant_id)
    demo = _get(client, w.ops.headers).json()
    provenance = next(c for c in demo["criteria"] if c["code"] == "PROVENANCE")
    assert demo["status"] == "PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT"
    assert provenance["met"] is False and "démonstration" in provenance["reason"]
