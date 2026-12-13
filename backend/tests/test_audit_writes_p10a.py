"""P10-A : chaque écriture réussie des pièces, achats et contrats laisse un événement d'audit.

Parcours réel par l'API ; un refus métier (409) n'en laisse aucun.
"""

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_maintenance import _report


def _events(client: TestClient, admin: dict[str, str], prefix: str) -> list[dict[str, Any]]:
    resp = client.get(f"{API}/audit-events", headers=admin, params={"page_size": 200})
    assert resp.status_code == 200, resp.text
    # Le journal est rendu du plus récent au plus ancien.
    return [e for e in reversed(resp.json()["items"]) if e["action"].startswith(prefix)]


def _post(client: TestClient, path: str, headers: dict[str, str], body: dict[str, Any] | None = None) -> Any:
    resp = client.post(f"{API}{path}", headers=headers, json=body)
    assert resp.status_code in (200, 201), (path, resp.text)
    return resp.json()


def test_parts_and_purchases_are_audited(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    keeper = api.user(w.t, "STOREKEEPER", "SITE", "S1")
    manager = api.user(w.t, "OPS_MANAGER", "TENANT")
    order = _report(client, w, _vehicle(client, w)).json()
    head = keeper.headers
    part = _post(client, "/parts", head, {"code": "AUD-1", "name": "Filtre", "unit": "EACH"})["spare_part_id"]
    valued = _post(client, "/parts", head, {"code": "AUD-2", "name": "Joint", "unit": "EACH"})[
        "spare_part_id"
    ]
    store = _post(
        client, "/part-stores", head, {"site_id": order["site_id"], "code": "AUD-M", "name": "Magasin"}
    )["spare_part_store_id"]
    base = {"spare_part_store_id": store, "spare_part_id": part}
    _post(client, "/part-movements/receipts", head, {**base, "quantity": "10", "reference": "BL-1"})
    _post(client, "/part-movements/issues", head, {**base, "quantity": "1", "reference": "BS-1"})
    booking = {**base, "work_order_id": order["work_order_id"], "quantity": "2"}
    for reference, action in (("R-1", "release"), ("R-2", "consume")):
        made = _post(client, "/part-reservations", head, {**booking, "reference": reference})
        _post(client, f"/part-reservations/{made['spare_part_reservation_id']}/{action}", head)
    refused = client.post(
        f"{API}/part-reservations", headers=head, json={**booking, "quantity": "999", "reference": "R-3"}
    )
    assert refused.status_code == 409
    priced = {"spare_part_store_id": store, "spare_part_id": valued}
    _post(
        client,
        "/part-movements/valued-receipts",
        head,
        {**priced, "quantity": "5", "unit_cost": "1000", "currency": "GNF", "reference": "BL-2"},
    )
    _post(client, "/part-movements/valued-issues", head, {**priced, "quantity": "1", "reference": "BS-2"})
    for reference, decision in (("RA-1", "APPROVE"), ("RA-2", "REJECT")):
        draft = _post(client, "/part-replenishments", head, {**base, "quantity": "4", "reference": reference})
        url = f"/part-replenishments/{draft['replenishment_id']}"
        _post(client, f"{url}/submit", head)
        _post(client, f"{url}/decision", manager.headers, {"action": decision, "note": "Contrôle"})
        if decision == "APPROVE":
            _post(
                client,
                "/parts-purchase-orders",
                head,
                {
                    "replenishment_id": draft["replenishment_id"],
                    "supplier_name": "Fournisseur fictif",
                    "supplier_reference": "DEV-1",
                },
            )

    events = _events(client, w.t.admin.headers, "parts.")
    assert [event["action"].removeprefix("parts.") for event in events] == [
        "create",
        "create",
        "store.create",
        "receipt",
        "issue",
        "reserve",
        "release",
        "reserve",
        "consume",
        "receipt",
        "issue",
        "replenishment.create",
        "replenishment.submit",
        "replenishment.approve",
        "purchase_order.create",
        "replenishment.create",
        "replenishment.submit",
        "replenishment.reject",
    ]
    for event in events:
        decided = event["action"] in ("parts.replenishment.approve", "parts.replenishment.reject")
        assert event["actor_user_id"] == str((manager if decided else keeper).user_id), event
        assert event["entity_id"] and event["outcome"] == "SUCCESS"


def test_contract_and_insurance_creation_are_audited(client: TestClient, api: Api) -> None:
    tenant = api.tenant()
    admin, site = tenant.admin.headers, str(tenant.sites["S1"])
    contract = {
        "site_id": site,
        "reference": "CTR-AUD-1",
        "title": "Contrat fictif",
        "contract_type": "SUPPLIER",
        "counterparty_name": "Contrepartie confidentielle",
    }
    contract_id = _post(client, "/legal-contracts", admin, contract)["contract_id"]
    assert client.post(f"{API}/legal-contracts", headers=admin, json=contract).status_code == 409
    policy_id = _post(
        client,
        "/insurance-policies",
        admin,
        {
            "site_id": site,
            "policy_number": "POL-SENSIBLE-1",
            "insurer_name": "Assureur fictif",
            "coverage_type": "FLEET",
            "coverage_start": "2026-01-01",
            "coverage_end": "2026-12-31",
        },
    )["insurance_policy_id"]
    events = _events(client, admin, "legal.")
    assert [(e["action"], e["entity_id"]) for e in events] == [
        ("legal.contract.create", contract_id),
        ("legal.insurance.create", policy_id),
    ]
    # Minimisation : ni contrepartie ni numéro de police recopiés dans le journal.
    assert "confidentielle" not in str(events) and "POL-SENSIBLE" not in str(events)
