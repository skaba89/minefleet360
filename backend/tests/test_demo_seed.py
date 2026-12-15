"""Générateur DEMO : chargement par les services, cohérence recalculée, isolation, droits, garde-fous."""

import os
import stat
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.cli import main
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.demo import credentials, generator, guards
from app.demo.catalog import SITE_ROLES, TENANT_ROLES, TENANTS
from app.demo.contracts import simulate_approval
from app.demo.guards import DemoRefused
from app.demo.verify import verify_demo
from app.seed import _Actor
from tests.conftest import API, Api

ANCHOR = date(2026, 10, 1)


@contextmanager
def dedicated_database() -> Iterator[None]:
    """La base de test partagée contient les tenants non DEMO des autres tests : le verrou « base dédiée »
    est vérifié à part (test_refused_*) et neutralisé seulement le temps d'un appel."""
    mp = pytest.MonkeyPatch()
    mp.setattr(guards, "non_demo_customer_tenants", lambda: [])
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(scope="module")
def demo(database: None) -> generator.DemoReport:
    with dedicated_database():
        return generator.seed_demo(profile="qa", seed=42, anchor=ANCHOR)


def test_qa_profile_covers_every_role_and_module(demo: generator.DemoReport) -> None:
    c = demo.counts
    assert c["tenants"] == 3 and c["sites"] == 5
    per_tenant_users = {t.code: 1 + len(TENANT_ROLES) + len(t.sites) * len(SITE_ROLES) for t in TENANTS}
    assert c["users"] == sum(per_tenant_users.values())
    roles = {(cred.tenant, cred.role) for cred in demo.credentials}
    for spec in TENANTS:  # les 13 rôles client de la matrice, sans rôle inventé
        assert {r for t, r in roles if t == spec.code} == {"TENANT_ADMIN", *TENANT_ROLES, *SITE_ROLES}
    for key in (
        "vehicles",
        "drivers",
        "assignments",
        "missions",
        "rotations",
        "weighings",
        "fuel_issues",
        "work_orders_closed",
        "work_orders_open",
        "hse_incidents",
        "hse_actions",
    ):
        assert c.get(key, 0) > 0, key
    # Scénarios négatifs présents : panne ouverte, mission bloquée, pesée en attente, incident critique.
    assert c["work_orders_open"] == c["missions_suspended"] == c["weighings_pending"] == 3
    assert c["hse_incidents_open"] == 3
    # Lot 2 : coûts valorisés, compteurs, pièces sur OT, pneus, inspections HSE (dont une non conforme).
    for key in (
        "fuel_purchases",
        "labour_rates",
        "meter_readings",
        "part_receipts",
        "part_issues",
        "tyres",
        "tyre_inspections",
        "tyres_scrapped",
        "hse_checklists",
        "hse_inspections",
    ):
        assert c.get(key, 0) > 0, key
    # Lot 3 : traceurs, zones et positions GPS calées sur les rotations.
    assert c["gps_trackers"] == c["assignments"] and c["geofences"] == 5 * c["sites"]
    assert c["gps_positions"] > 1000
    # Lot 5 : un plan préventif par engin de transport, aucune échéance fabriquée (moteur non activé).
    assert c["preventive_plans"] == c["assignments"] and "preventive_dues" not in c
    assert c["hse_inspections_non_compliant"] == 3 and "fuel_receipts" not in c
    # Jour J : des missions en cours et planifiées (la liste « en cours » n'est pas vide à l'ouverture).
    assert c["missions_live"] > 0 and c["missions_planned"] == 3
    # Un contrat de transport fictif et son tarif par site.
    assert c["contracts"] == c["sites"]
    # Les mots de passe ne dérivent pas de la graine (jamais reproductibles) et sont tous distincts.
    passwords = [cred.password for cred in demo.credentials]
    assert len(set(passwords)) == len(passwords)


def test_verify_recomputes_every_indicator(demo: generator.DemoReport) -> None:
    checks = verify_demo(ANCHOR)
    failed = [c for c in checks if not c.ok]
    assert not failed, failed
    names = {c.name for c in checks}
    assert any("isolation" in n for n in names) and any("tonnage" in n for n in names)
    assert any("main-d'œuvre" in n for n in names) and any("pneus" in n for n in names)
    assert any(n.startswith("GPS") for n in names)
    assert len({c.tenant for c in checks}) == 3


def test_reseed_is_idempotent(demo: generator.DemoReport) -> None:
    with dedicated_database():
        again = generator.seed_demo(profile="qa", seed=42, anchor=ANCHOR)
    assert sorted(again.skipped) == sorted(t.code for t in TENANTS)
    assert again.counts == {} and again.credentials == []


def test_demo_accounts_use_real_api_and_real_permissions(
    demo: generator.DemoReport, client: TestClient
) -> None:
    api = Api(client, None)  # type: ignore[arg-type]
    creds = {(c.tenant, c.role, c.site): c for c in demo.credentials}
    ops = creds[("demo-bauxite", "OPS_MANAGER", None)]
    headers = api.login("demo-bauxite", ops.email, ops.password)
    vehicles = client.get(f"{API}/vehicles", headers=headers, params={"page_size": 100})
    assert vehicles.status_code == 200
    numbers = {v["fleet_number"] for v in vehicles.json()["items"]}
    assert "DEMO-CAM-001" in numbers and all(n.startswith("DEMO-") for n in numbers)
    missions = client.get(f"{API}/missions", headers=headers, params={"page_size": 5})
    assert missions.status_code == 200 and missions.json()["items"]
    # Le conducteur n'a pas accès au parc ; le compte d'une société est refusé dans une autre.
    driver = creds[("demo-bauxite", "DRIVER", "BOKE-MINE")]
    assert (
        client.get(
            f"{API}/vehicles", headers=api.login("demo-bauxite", driver.email, driver.password)
        ).status_code
        == 403
    )
    refused = client.post(
        f"{API}/auth/login", json={"workspace_code": "demo-tlm", "email": ops.email, "password": ops.password}
    )
    assert refused.status_code == 401


def test_fictitious_contracts_give_a_margin_and_say_they_are_simulated(
    demo: generator.DemoReport, client: TestClient
) -> None:
    api = Api(client, None)  # type: ignore[arg-type]
    creds = {(c.role, c.site): c for c in demo.credentials if c.tenant == "demo-bauxite"}
    headers = {
        role: api.login("demo-bauxite", creds[(role, None)].email, creds[(role, None)].password)
        for role in ("DIRECTION", "FINANCE")
    }
    contracts = client.get(f"{API}/legal-contracts", headers=headers["DIRECTION"]).json()["items"]
    assert {c["reference"] for c in contracts} == {"DEMO-CT-BOKE-MINE", "DEMO-CT-BOFFA-PORT"}
    for c in contracts:
        assert c["status"] == "APPROVED"
        assert "fictif" in c["counterparty_name"] and "approbation simulée" in c["title"]
        # Aucun document n'est prétendu : ni déposé, ni vérifié.
        documents = client.get(
            f"{API}/legal-contracts/{c['contract_id']}/documents", headers=headers["DIRECTION"]
        )
        assert documents.status_code == 200 and documents.json() == []
    report = client.get(
        f"{API}/finance/revenue",
        headers=headers["FINANCE"],
        params={"from": "2026-09-15T00:00:00Z", "to": f"{ANCHOR.isoformat()}T00:00:00Z"},
    ).json()
    assert {c["contract_reference"] for c in report["contracts"]} == {c["reference"] for c in contracts}
    assert all(s["missions_without_contract"] == 0 and float(s["revenue"]) > 0 for s in report["sites"])


def test_simulated_approval_is_refused_outside_demo(api: Api) -> None:
    t = api.tenant(sites=("S1",))
    draft = {
        "site_id": str(t.sites["S1"]),
        "reference": "CT-REEL",
        "title": "Contrat",
        "contract_type": "TRANSPORT",
        "counterparty_name": "Client",
        "document_sha256": "a" * 64,
    }
    created = api.client.post(f"{API}/legal-contracts", headers=t.admin.headers, json=draft)
    assert created.status_code == 201, created.text
    reviewer = _Actor(t.tenant_id, api.user(t, "DIRECTION").user_id, "CUSTOMER", SystemClock())
    with pytest.raises(DemoRefused, match="non DEMO"):
        simulate_approval(reviewer, uuid.UUID(created.json()["contract_id"]))
    rows = api.client.get(f"{API}/legal-contracts", headers=t.admin.headers).json()["items"]
    assert [r["status"] for r in rows] == ["DRAFT"]


def test_reset_credentials_rotates_demo_passwords_only(
    demo: generator.DemoReport, client: TestClient, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    old = next(c for c in demo.credentials if c.tenant == "demo-tlm" and c.role == "HSE")
    with dedicated_database():
        fresh = {c.email: c for c in credentials.reset_credentials("demo-tlm")}
    assert old.email in fresh and fresh[old.email].password != old.password
    login = lambda pwd: client.post(  # noqa: E731
        f"{API}/auth/login", json={"workspace_code": "demo-tlm", "email": old.email, "password": pwd}
    )
    assert login(old.password).status_code == 401
    assert login(fresh[old.email].password).status_code == 200
    with dedicated_database(), pytest.raises(DemoRefused):
        credentials.reset_credentials("fictif-minier")


def test_credentials_file_is_private_and_never_overwritten(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = str(tmp_path / "comptes.tsv")
    rows = [generator.Credential("demo-tlm", "HSE", None, "hse@demo-tlm.example.com", "Demo-x")]
    assert credentials.write_credentials(path, rows) == 1
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    with pytest.raises(FileExistsError):
        credentials.write_credentials(path, rows)
    with pytest.raises(DemoRefused):
        credentials.ensure_new_file(path)


def test_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings().model_copy(update={"env": "production"})
    with pytest.raises(DemoRefused, match="production"):
        generator.seed_demo(settings=settings)


def test_refused_when_database_holds_a_non_demo_customer(api: Api) -> None:
    api.tenant(sites=("S1",))  # un vrai client (is_demo = false) suffit à interdire toute commande DEMO
    assert guards.non_demo_customer_tenants()
    with pytest.raises(DemoRefused, match="non DEMO"):
        generator.seed_demo()
    with pytest.raises(DemoRefused):
        credentials.reset_credentials("demo-tlm")


def test_cli_verify_and_refusal(
    demo: generator.DemoReport, api: Api, capsys: pytest.CaptureFixture[str], tmp_path
) -> None:  # type: ignore[no-untyped-def]
    assert main(["demo", "verify", "--anchor", ANCHOR.isoformat()]) == 0  # lecture seule : pas de verrou
    assert "contrôles réussis" in capsys.readouterr().out
    api.tenant(sites=("S1",))
    out = str(tmp_path / "c.tsv")
    assert main(["demo", "seed", "--profile", "qa", "--credentials-out", out]) == 3
    assert not os.path.exists(out)


def test_me_flags_demo_workspace(demo: generator.DemoReport, client: TestClient, api: Api) -> None:
    hse = next(c for c in demo.credentials if c.tenant == "demo-or-hg" and c.role == "HSE")
    me = client.get(f"{API}/me", headers=api.login("demo-or-hg", hse.email, hse.password))
    assert me.status_code == 200 and me.json()["is_demo"] is True
    t = api.tenant(sites=("S1",))  # société normale : aucun bandeau de démonstration
    assert client.get(f"{API}/me", headers=t.admin.headers).json()["is_demo"] is False


def test_live_feed_sends_positions_through_the_tracker_api(
    demo: generator.DemoReport, client: TestClient
) -> None:
    from app.demo import live

    def send(token: str, payload: bytes) -> int:
        resp = client.post(
            f"{API}/gps/telemetry",
            content=payload,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        return resp.status_code

    with dedicated_database():
        report = live.live_feed(send=send, interval_s=0, duration_min=0, sleep=lambda _: None)
    assert report.trackers > 0
    assert report.sent == report.trackers and report.accepted == report.sent, report.refused
    with pytest.raises(DemoRefused):
        live.http_sender("https://minefleet.example.com")


def test_live_speeds_stay_under_the_demo_limit_except_the_fast_return() -> None:
    from datetime import UTC, datetime, timedelta

    from app.demo import live
    from app.demo.gps import DEMO_SPEED_LIMIT_KMH

    start = datetime(2026, 12, 22, 8, tzinfo=UTC)

    def speeds(legs: tuple[live.Leg, ...]) -> list[float]:
        e = live.Emitter(
            uuid.uuid4(), "T", "BOKE-MINE", "tok", "dev", phase_min=0, active_from=start, legs=legs
        )
        return [
            live.position(e, start + timedelta(minutes=m / 2), start)[2] for m in range(int(live.CYCLE * 2))
        ]

    normal, fast = speeds(live.LEGS), speeds(live.FAST_LEGS)
    limit = float(DEMO_SPEED_LIMIT_KMH)
    assert 30 <= max(normal) <= limit  # vitesses de piste plausibles, sous la limite DEMO
    assert (
        max(fast) > limit and 16 <= sum(v > limit for v in fast) <= 18
    )  # ~9 min au-dessus, puis sous la limite


def test_demo_sites_carry_a_speed_limit_and_history_never_exceeds_it(
    demo: generator.DemoReport, client: TestClient, api: Api
) -> None:
    from app.demo.gps import DEMO_SPEED_LIMIT_KMH

    assert demo.counts["gps_speed_limits"] == sum(len(t.sites) for t in TENANTS)
    ops = next(c for c in demo.credentials if c.tenant == TENANTS[0].code and c.role == "OPS_MANAGER")
    headers = api.login(ops.tenant, ops.email, ops.password)
    sites = client.get(f"{API}/sites", headers=headers).json()["items"]
    for site in sites:
        policy = client.get(f"{API}/sites/{site['site_id']}/gps-policy", headers=headers).json()
        assert float(policy["speed_limit_kmh"]) == float(DEMO_SPEED_LIMIT_KMH), site["code"]
    alerts = client.get(f"{API}/gps/alerts", params={"kind": "OVERSPEED"}, headers=headers).json()
    assert alerts["total"] == 0, [
        (a["fleet_number"], a["peak_speed_kmh"], a["opened_at"]) for a in alerts["items"]
    ]  # l'historique reste sous la limite : seules les émissions en direct alertent


def test_live_fast_return_opens_an_overspeed_alert(
    demo: generator.DemoReport, client: TestClient, api: Api
) -> None:
    from datetime import UTC, datetime, timedelta

    from app.demo import live

    def send(token: str, payload: bytes) -> int:
        return client.post(
            f"{API}/gps/telemetry",
            content=payload,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        ).status_code

    with dedicated_database():
        emitters = live.prepare()
    fast = {e.fleet_number for e in emitters if e.legs is live.FAST_LEGS}
    assert fast and len(fast) < len(emitters)
    report = live.FeedReport(trackers=len(emitters))
    now = datetime.now(UTC)
    # Phase de l'engin d'indice 1 : 11 min ; 46 min plus tard il est à 57 min du cycle, sur le retour rapide.
    live.tick(emitters, send, now, now - timedelta(minutes=46), report)
    assert report.accepted == report.sent, report.refused
    # Premier espace DEMO : ses mots de passe ne sont pas renouvelés par les autres tests du module.
    ops = next(c for c in demo.credentials if c.tenant == TENANTS[0].code and c.role == "OPS_MANAGER")
    headers = api.login(ops.tenant, ops.email, ops.password)
    page = client.get(f"{API}/gps/alerts", params={"kind": "OVERSPEED"}, headers=headers).json()
    opened = {a["fleet_number"] for a in page["items"] if a["closed_at"] is None}
    assert opened and opened <= fast
    assert all(float(a["peak_speed_kmh"]) > float(a["speed_limit_kmh"]) for a in page["items"])
