"""P8-13 : route de suggestions de dispatching, en lecture seule, explicable et cloisonnée.

Données fictives. La route réutilise le vivier du lot 13 : elle ne doit jamais proposer un engin
ou un conducteur non éligible (maintenance, immobilisation, suspension HSE, mission en cours),
ne rien écrire, et rester indiscernable (404) hors du tenant ou du périmètre de sites.
"""

import uuid

from fastapi.testclient import TestClient

from app.dispatch.suggestions import (
    CAPACITY_NOT_REQUESTED,
    CONSTRAINTS_MET,
    CONSTRAINTS_NOT_EVALUATED,
    DISTANCE_NO_POSITION,
    HUMAN_NOTICE,
)
from tests.conftest import API, Api
from tests.test_assignment import World, _driver_status, _vehicle_status, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _mission, _refs
from tests.test_dispatch_recommendation_guarantees import _count


def _url(w: World, site: str = "S1") -> str:  # noqa: F811
    return f"{API}/sites/{w.t.sites[site]}/dispatch/suggestions"


def test_nominal_suggestion_is_explained_and_only_advisory(client: TestClient, w: World) -> None:  # noqa: F811
    ready = _assignment(client, w)
    before = {table: _count(w, table) for table in ("vehicle_assignment", "mission", "audit_event")}

    for headers in (w.ops.headers, w.dispatcher.headers):
        resp = client.get(_url(w), headers=headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["site_id"] == str(w.t.sites["S1"])
        assert body["requires_human_validation"] is True
        assert body["notice"] == HUMAN_NOTICE
        assert "Classement déterministe" in body["ranking"]
        assert "Aucun gain opérationnel" in body["baseline_comparison"]
        [suggestion] = body["suggestions"]
        assert suggestion["vehicle_assignment_id"] == ready["vehicle_assignment_id"]
        assert suggestion["vehicle_id"] == ready["vehicle_id"]
        assert suggestion["driver_id"] == ready["driver_id"]
        assert suggestion["requires_human_validation"] is True
        assert suggestion["rank"] == suggestion["baseline_rank"] == 1 and suggestion["eta_seconds"] is None
        assert any("valider par un régulateur" in reason for reason in suggestion["reasons"])
        assert suggestion["constraints_met"] == list(CONSTRAINTS_MET)
        assert suggestion["constraints_not_evaluated"] == [
            CAPACITY_NOT_REQUESTED,
            DISTANCE_NO_POSITION,
            *CONSTRAINTS_NOT_EVALUATED,
        ]
        assert body["excluded"] == []

    # Lecture seule : ni affectation, ni mission, ni journal d'audit.
    assert {table: _count(w, table) for table in before} == before


def test_ineligible_vehicles_and_drivers_are_never_suggested(client: TestClient, w: World) -> None:  # noqa: F811
    ready = _assignment(client, w)
    in_maintenance = _assignment(client, w)
    assert _vehicle_status(client, w, in_maintenance["vehicle_id"], "IN_MAINTENANCE").status_code == 200
    immobilized = _assignment(client, w)
    assert _vehicle_status(client, w, immobilized["vehicle_id"], "IMMOBILIZED").status_code == 200
    hse_suspended = _assignment(client, w)
    body = {"status": "SUSPENDED", "suspension_reason_code": "HSE_DECISION"}
    assert _driver_status(client, w, hse_suspended["driver_id"], body).status_code == 200
    busy = _assignment(client, w)
    assert _mission(client, w, busy, _refs(client, w)).status_code == 201
    other_site = _assignment(client, w, site="S2")

    resp = client.get(_url(w), headers=w.ops.headers)
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert [s["vehicle_assignment_id"] for s in out["suggestions"]] == [ready["vehicle_assignment_id"]]
    excluded = {e["vehicle_assignment_id"]: e["reasons"] for e in out["excluded"]}
    assert set(excluded) == {
        a["vehicle_assignment_id"] for a in (in_maintenance, immobilized, hse_suspended, busy)
    }
    assert any("Engin non disponible" in r for r in excluded[in_maintenance["vehicle_assignment_id"]])
    assert any("Engin non disponible" in r for r in excluded[immobilized["vehicle_assignment_id"]])
    assert any("décision HSE" in r for r in excluded[hse_suspended["vehicle_assignment_id"]])
    assert any("mission non terminée" in r for r in excluded[busy["vehicle_assignment_id"]])
    # Un autre site n'apparaît ni en suggestion ni en exclusion.
    assert other_site["vehicle_assignment_id"] not in resp.text


def test_no_data_gives_empty_lists_without_error(client: TestClient, w: World) -> None:  # noqa: F811
    resp = client.get(_url(w), headers=w.ops.headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["suggestions"] == [] and resp.json()["excluded"] == []


def test_foreign_tenant_site_is_indistinguishable_from_missing(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    _assignment(client, w)
    other = api.tenant()
    foreign_ops = api.user(other, "OPS_MANAGER")
    foreign = client.get(_url(w), headers=foreign_ops.headers)
    missing = client.get(f"{API}/sites/{uuid.uuid4()}/dispatch/suggestions", headers=foreign_ops.headers)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["code"] == missing.json()["code"] == "NOT_FOUND"
    assert str(w.t.sites["S1"]) not in foreign.text


def test_site_outside_scope_is_not_found(client: TestClient, w: World) -> None:  # noqa: F811
    _assignment(client, w, site="S2")
    resp = client.get(_url(w, "S2"), headers=w.dispatcher.headers)  # répartiteur limité au site S1
    assert resp.status_code == 404 and resp.json()["code"] == "NOT_FOUND"


def test_role_without_dispatch_permission_is_denied(client: TestClient, w: World) -> None:  # noqa: F811
    _assignment(client, w)
    for headers in (w.hr.headers, w.t.admin.headers):
        resp = client.get(_url(w), headers=headers)
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == "PERMISSION_DENIED"
