"""Générateur DEMO : chargement par les services, cohérence recalculée, isolation, droits, garde-fous."""

import argparse
import itertools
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
    # Balise à l'arrêt pour chaque engin sans mission de transport (silhouettes de tous les types).
    assert c["gps_beacons"] == sum(line.count for t in TENANTS for line in t.fleet if not line.hauls)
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


# --- Qualification P7 (#1000, #1002) : vitesses, alerte d'excès, tour de contrôle, séparation DEMO ---


def _tenant_ids() -> dict[str, uuid.UUID]:
    from app.demo.verify import _tenant

    found = {spec.code: _tenant(spec.code) for spec in TENANTS}
    return {code: t.tenant_id for code, t in found.items() if t is not None}


def _scalar(tenant_id: uuid.UUID, sql: str, **params: object) -> object:
    from sqlalchemy import text

    from app.core.db import new_session
    from app.core.tenancy import set_tenant_context

    db = new_session()
    try:
        set_tenant_context(db, tenant_id)
        return db.execute(text(sql), {"tenant": tenant_id, **params}).scalar()
    finally:
        db.close()


def test_live_speeds_are_the_announced_track_speeds_and_positions_follow_them() -> None:
    """≈ 31 km/h chargé, ≈ 36 km/h à vide, ≈ 48 km/h pour le retour trop rapide, 0 à l'arrêt ; limite 40 km/h.

    Cohérence temporelle : la distance parcourue entre deux positions émises correspond à la vitesse
    annoncée."""
    from datetime import UTC, datetime, timedelta

    from app.demo import live
    from app.demo.gps import DEMO_SPEED_LIMIT_KMH, DUMP, LOAD
    from app.fleet.gps_history import haversine_m

    assert DEMO_SPEED_LIMIT_KMH == 40
    start = datetime(2026, 12, 22, 8, tzinfo=UTC)

    def leg_speed(
        legs: tuple[live.Leg, ...], origin: tuple[float, float], dest: tuple[float, float]
    ) -> float:
        e = live.Emitter(
            uuid.uuid4(), "T", "BOKE-MINE", "tok", "dev", phase_min=0, active_from=start, legs=legs
        )
        elapsed = 0.0
        for minutes, o, d in legs:
            if (o, d) == (origin, dest):
                middle = start + timedelta(minutes=elapsed + minutes / 2)
                a, b = (
                    live.position(e, middle, start),
                    live.position(e, middle + timedelta(seconds=30), start),
                )
                assert a[2] == b[2]
                # Distance réellement parcourue en 30 s, convertie en km/h : égale à la vitesse émise.
                moved = haversine_m(a[0], a[1], b[0], b[1]) / 30 * 3.6
                assert abs(moved - a[2]) < 0.5, (moved, a[2])
                return a[2]
            elapsed += minutes
        raise AssertionError((origin, dest))

    assert 30 <= leg_speed(live.LEGS, LOAD, DUMP) <= 32  # route chargée
    assert 35 <= leg_speed(live.LEGS, DUMP, LOAD) <= 37  # retour à vide
    assert 30 <= leg_speed(live.FAST_LEGS, LOAD, DUMP) <= 32  # même route chargée pour l'engin rapide
    assert 47 <= leg_speed(live.FAST_LEGS, DUMP, LOAD) <= 49  # retour trop rapide : seul excès
    assert leg_speed(live.LEGS, LOAD, LOAD) == leg_speed(live.LEGS, DUMP, DUMP) == 0.0  # attente, chargement


def test_live_missions_of_the_loaded_history_stay_under_the_demo_limit() -> None:
    """Missions en cours du jour J : même au plus court de chaque plage, aucune position au-dessus de 40 km/h.

    Défaut reproduit sur cedd11c : une plage unique de 8 à 20 min par étape faisait parcourir la route chargée
    (7,2 km) en 8 min, soit jusqu'à 59 km/h, et ouvrait de fausses alertes dans l'historique chargé."""
    import random
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from app.demo.catalog import PROFILES
    from app.demo.gps import DEMO_SPEED_LIMIT_KMH, GpsMixin

    class Harness(GpsMixin):
        def __init__(self) -> None:
            self.rng = random.Random(42)
            self.profile = PROFILES["qa"]
            self.start = datetime(2026, 12, 8, tzinfo=UTC)
            self.points: list[tuple[datetime, float, float, float]] = []

        def _send(self, hauler: object, points: list[tuple[datetime, float, float, float]]) -> None:
            self.points.extend(points)

    builder = generator._TenantBuilder
    for steps in builder.LIVE_STEPS:
        for pick in (min, max):
            h = Harness()
            t = datetime(2026, 12, 22, 6, tzinfo=UTC)
            timeline = []
            for kind in steps:
                t += timedelta(minutes=pick(builder.LIVE_STEP_MINUTES[kind]))
                timeline.append((kind, t))
            timeline.append(("NOW", t + timedelta(minutes=6)))
            h.gps_mission({"site": "BOKE-MINE", "km": Decimal(0)}, timeline, returns=False)
            assert h.points and max(p[3] for p in h.points) <= DEMO_SPEED_LIMIT_KMH, (steps, pick)
    # Départs échelonnés et bornés : la dernière mission en cours finit avant l'instant présent (150 min).
    longest = sum(hi for _, hi in builder.LIVE_STEP_MINUTES.values()) + 6
    assert 7 * (builder.LIVE_STAGGER_SLOTS - 1) + longest < 150


def test_loaded_history_is_coherent_and_never_exceeds_the_limit(demo: generator.DemoReport) -> None:
    """Historique chargé, les trois sociétés : vitesses ≤ 40 km/h, aucune alerte d'excès, horodatages
    strictement croissants par engin, jamais dans le futur, déplacements compatibles avec le temps écoulé."""
    from datetime import UTC, datetime, time, timedelta

    from sqlalchemy import func, select

    from app.core.db import new_session
    from app.core.tenancy import set_tenant_context
    from app.demo.gps import DEMO_SPEED_LIMIT_KMH
    from app.fleet.gps_alert_models import GpsAlert
    from app.fleet.gps_history import haversine_m
    from app.fleet.gps_models import FleetGpsPosition

    history_end = datetime.combine(ANCHOR, time(0, 0), UTC) + timedelta(days=1)
    limit = float(DEMO_SPEED_LIMIT_KMH)
    tenants = _tenant_ids()
    assert len(tenants) == 3
    for code, tenant_id in tenants.items():
        db = new_session()
        try:
            set_tenant_context(db, tenant_id)
            rows = db.execute(
                select(
                    FleetGpsPosition.vehicle_id,
                    FleetGpsPosition.device_id,
                    FleetGpsPosition.recorded_at,
                    FleetGpsPosition.received_at,
                    FleetGpsPosition.latitude,
                    FleetGpsPosition.longitude,
                    FleetGpsPosition.speed_kmh,
                )
                .where(FleetGpsPosition.recorded_at < history_end)
                .order_by(FleetGpsPosition.vehicle_id, FleetGpsPosition.recorded_at)
            ).all()
            alerts = db.scalar(
                select(func.count())
                .select_from(GpsAlert)
                .where(GpsAlert.kind == "OVERSPEED", GpsAlert.opened_at < history_end)
            )
        finally:
            db.close()
        assert len(rows) > 100, code
        assert alerts == 0, code
        assert all(r.device_id.startswith(("DEMO-TRK-", "DEMO-BAL-")) for r in rows), code
        assert max(r.speed_kmh or 0.0 for r in rows) <= limit, code
        # Reçu après la mesure (jamais une mesure datée du futur par rapport à sa réception).
        assert all(r.received_at >= r.recorded_at for r in rows), code
        for a, b in itertools.pairwise(rows):
            if a.vehicle_id != b.vehicle_id:
                continue
            seconds = (b.recorded_at - a.recorded_at).total_seconds()
            assert seconds > 0, (code, a.recorded_at)
            implied = haversine_m(a.latitude, a.longitude, b.latitude, b.longitude) / seconds * 3.6
            assert implied <= limit, (code, a.recorded_at, round(implied, 1))


def test_speed_limits_are_set_on_demo_sites_only(
    demo: generator.DemoReport, client: TestClient, api: Api
) -> None:
    from app.demo.gps import DEMO_SPEED_LIMIT_KMH

    tenants = _tenant_ids()
    for spec in TENANTS:
        limited = _scalar(
            tenants[spec.code],
            "SELECT count(*) FROM site_gps_policy WHERE tenant_id = :tenant AND speed_limit_kmh = :limit",
            limit=DEMO_SPEED_LIMIT_KMH,
        )
        assert limited == len(spec.sites), spec.code
    # Aucune politique d'une société non DEMO n'a été posée par un compte DEMO ;
    # un nouveau client n'a pas de limite.
    demo_users = ",".join(
        str(
            _scalar(
                tid,
                "SELECT string_agg(user_account_id::text, ',') FROM user_account WHERE tenant_id = :tenant",
            )
        )
        for tid in tenants.values()
    )
    for code in guards.non_demo_customer_tenants():
        from app.demo.verify import _tenant

        other = _tenant(code)
        assert other is not None and not other.is_demo
        foreign = _scalar(
            other.tenant_id,
            "SELECT count(*) FROM site_gps_policy WHERE tenant_id = :tenant "
            "AND updated_by::text = ANY(string_to_array(:ids, ','))",
            ids=demo_users,
        )
        assert foreign == 0, code
    t = api.tenant(sites=("S1",))
    reader = api.user(t, "OPS_MANAGER")
    policy = client.get(f"{API}/sites/{t.sites['S1']}/gps-policy", headers=reader.headers)
    assert policy.status_code == 200 and policy.json()["speed_limit_kmh"] is None


def _physical_snapshot(tenant_id: uuid.UUID, vehicle_id: uuid.UUID) -> dict[str, object]:
    """Tout ce qu'une sanction ou une action automatique modifierait : statuts, affectations, ordres de
    travail,
    incidents HSE, missions, conducteurs, notifications envoyées."""
    queries = {
        "vehicle_status": "SELECT status FROM vehicle WHERE tenant_id = :tenant AND vehicle_id = :vehicle",
        "vehicle_version": "SELECT row_version FROM vehicle "
        "WHERE tenant_id = :tenant AND vehicle_id = :vehicle",
        "assignments": "SELECT string_agg(status || ':' || row_version, ',' ORDER BY vehicle_assignment_id) "
        "FROM vehicle_assignment WHERE tenant_id = :tenant",
        "work_orders": "SELECT count(*) FROM work_order WHERE tenant_id = :tenant",
        "hse_incidents": "SELECT count(*) FROM hse_incident WHERE tenant_id = :tenant",
        "missions": "SELECT string_agg(status || ':' || row_version, ',' ORDER BY mission_id) FROM mission "
        "WHERE tenant_id = :tenant",
        "drivers": "SELECT string_agg(status, ',' ORDER BY driver_id) FROM driver WHERE tenant_id = :tenant",
        # Personne n'a demandé de notification externe dans l'espace DEMO : aucun message n'est mis en file.
        "notifications": "SELECT count(*) FROM notification_outbox WHERE tenant_id = :tenant",
    }
    return {name: _scalar(tenant_id, sql, vehicle=vehicle_id) for name, sql in queries.items()}


def test_overspeed_journey_alert_control_tower_closure_history_and_no_automatic_action(
    demo: generator.DemoReport, client: TestClient, api: Api
) -> None:
    """Parcours S20 de bout en bout, par l'API réelle : l'excès ouvre une alerte qui désigne l'engin et sa
    vitesse, visible dans la tour de contrôle ; elle se ferme sous la limite, se prend en compte et reste dans
    l'historique. Aucune décision automatique : ni immobilisation, ni ordre de travail, ni incident, ni
    changement de mission."""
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
    code = TENANTS[0].code
    tenant_id = _tenant_ids()[code]
    sites = {s.code for s in TENANTS[0].sites}
    fast = next(e for e in emitters if e.legs is live.FAST_LEGS and e.site_code in sites)
    ops = next(c for c in demo.credentials if c.tenant == code and c.role == "OPS_MANAGER")
    headers = api.login(ops.tenant, ops.email, ops.password)
    before = _physical_snapshot(tenant_id, fast.vehicle_id)

    def at(cycle_minute: float, offset_s: int) -> None:
        """Position de l'engin rapide à la minute `cycle_minute` de son cycle, datée maintenant + offset."""
        now = datetime.now(UTC) + timedelta(seconds=offset_s)
        start = now - timedelta(minutes=cycle_minute - fast.phase_min)
        report = live.FeedReport(trackers=1)
        live.tick([fast], send, now, start, report)
        assert report.accepted == report.sent == 1, report.refused

    def overspeed() -> list[dict]:  # type: ignore[type-arg]
        page = client.get(
            f"{API}/gps/alerts", params={"kind": "OVERSPEED", "page_size": 100}, headers=headers
        )
        assert page.status_code == 200, page.text
        return [a for a in page.json()["items"] if a["vehicle_id"] == str(fast.vehicle_id)]

    def tower() -> list[dict]:  # type: ignore[type-arg]
        page = client.get(
            f"{API}/control-tower/signals",
            params={"fleet_number": fast.fleet_number, "page_size": 100},
            headers=headers,
        )
        assert page.status_code == 200, page.text
        return [s for s in page.json()["items"] if s["source"] == "GPS_ALERT" and s["code"] == "OVERSPEED"]

    at(30, 3)  # route chargée, ≈ 31 km/h : sous la limite (referme une alerte laissée par un test précédent)
    known = {a["gps_alert_id"] for a in overspeed()}
    assert all(a["closed_at"] is not None for a in overspeed())
    at(55, 6)  # retour à vide trop rapide, ≈ 48 km/h
    at(57, 9)
    opened = [a for a in overspeed() if a["gps_alert_id"] not in known]
    assert len(opened) == 1
    alert = opened[0]
    assert alert["fleet_number"] == fast.fleet_number and alert["fleet_number"].startswith("DEMO-CAM-")
    assert 47 <= alert["peak_speed_kmh"] <= 49 and float(alert["speed_limit_kmh"]) == 40.0
    assert alert["closed_at"] is None and alert["acknowledged_at"] is None
    signals = [s for s in tower() if s["signal_id"] == alert["gps_alert_id"]]
    assert len(signals) == 1
    signal = signals[0]
    assert signal["vehicle_fleet_number"] == fast.fleet_number and signal["state"] == "NEW"
    assert signal["source_state"] == "ONGOING" and signal["link"].startswith("/flotte-gps/alertes")

    at(5, 12)  # attente au chargement, à l'arrêt : l'alerte se ferme d'elle-même
    closed = next(a for a in overspeed() if a["gps_alert_id"] == alert["gps_alert_id"])
    assert closed["closed_at"] is not None and closed["peak_speed_kmh"] == alert["peak_speed_kmh"]
    ended = [s for s in tower() if s["signal_id"] == alert["gps_alert_id"]]
    assert [s["source_state"] for s in ended] == ["ENDED"]  # terminée mais jamais prise en compte : à traiter

    ack = client.post(
        f"{API}/gps/alerts/{alert['gps_alert_id']}/acknowledge",
        json={"note": "Rappel de la limite au conducteur (démonstration)"},
        headers=headers,
    )
    assert ack.status_code == 200, ack.text
    assert [s for s in tower() if s["signal_id"] == alert["gps_alert_id"]] == []
    history = next(a for a in overspeed() if a["gps_alert_id"] == alert["gps_alert_id"])
    assert history["acknowledged_at"] is not None and history["closed_at"] is not None
    assert history["opened_at"] < history["closed_at"]

    # Aucune action physique ni sanction automatique : rien d'autre n'a changé dans la société.
    assert _physical_snapshot(tenant_id, fast.vehicle_id) == before


def test_demo_and_physical_data_stay_separate(
    demo: generator.DemoReport, client: TestClient, api: Api
) -> None:
    """Les sociétés DEMO ne portent aucune donnée de provenance PHYSICAL ; leurs positions viennent des seuls
    traceurs DEMO ; une société réelle ne voit ni leurs alertes, ni leurs engins, ni leurs contrats."""
    tenants = _tenant_ids()
    for code, tenant_id in tenants.items():
        for table in ("iot_gateway", "iot_sensor", "iot_wheel_measurement"):
            physical = _scalar(
                tenant_id,
                f"SELECT count(*) FROM {table} WHERE tenant_id = :tenant AND source_kind = 'PHYSICAL'",  # noqa: S608
            )
            assert physical == 0, (code, table)
        devices = _scalar(
            tenant_id,
            "SELECT count(*) FROM fleet_gps_position "
            "WHERE tenant_id = :tenant AND device_id NOT LIKE 'DEMO-TRK-%' "
            "AND device_id NOT LIKE 'DEMO-BAL-%'",
        )
        assert devices == 0, code
    ops = next(c for c in demo.credentials if c.tenant == TENANTS[0].code and c.role == "OPS_MANAGER")
    headers = api.login(ops.tenant, ops.email, ops.password)
    coverage = client.get(f"{API}/control-tower/signals", headers=headers).json()["sources"]
    wheel = next(c for c in coverage if c["source"] == "WHEEL_REVIEW")
    assert wheel["status"] in {"NO_DATA", "NOT_AUTHORIZED"}  # jamais « zéro anomalie » sans capteur physique
    real = api.tenant(sites=("S1",))
    for path in ("/gps/alerts", "/legal-contracts", "/vehicles"):
        page = client.get(f"{API}{path}", headers=real.admin.headers)
        assert page.status_code in (200, 403), (path, page.text)
        if page.status_code == 200:
            assert all("DEMO" not in str(item) for item in page.json()["items"]), path


def _draft(client: TestClient, headers: dict[str, str], site_id: object, reference: str) -> uuid.UUID:
    created = client.post(
        f"{API}/legal-contracts",
        headers=headers,
        json={
            "site_id": str(site_id),
            "reference": reference,
            "title": "Contrat de transport",
            "contract_type": "TRANSPORT",
            "counterparty_name": "Client",
            "document_sha256": "b" * 64,
        },
    )
    assert created.status_code == 201, created.text
    return uuid.UUID(created.json()["contract_id"])


def test_simulated_approval_is_impossible_for_a_real_company(
    demo: generator.DemoReport, client: TestClient, api: Api, capsys: pytest.CaptureFixture[str], tmp_path
) -> None:  # type: ignore[no-untyped-def]
    """#1000 : l'approbation sans document n'existe ni par l'API, ni par la commande `minefleet`, ni par un
    appel direct au service, pour une société réelle (non `is_demo`)."""
    import pathlib

    from fastapi.routing import APIRoute

    from app.main import app

    real = api.tenant(sites=("S1",))
    contract_id = _draft(client, real.admin.headers, real.sites["S1"], "CT-REEL-P7")
    direction = api.user(real, "DIRECTION")
    status = lambda: next(  # noqa: E731
        r["status"]
        for r in client.get(f"{API}/legal-contracts", headers=real.admin.headers).json()["items"]
        if r["contract_id"] == str(contract_id)
    )

    # API : aucune route ne mène au module DEMO ; le circuit réel exige un justificatif vérifié et analysé.
    def endpoints(routes: list) -> list[APIRoute]:  # type: ignore[type-arg]
        found: list[APIRoute] = []
        for r in routes:
            if isinstance(r, APIRoute):
                found.append(r)
            elif hasattr(r, "original_router"):  # routeur inclus (FastAPI récent)
                found += endpoints(r.original_router.routes)
        return found

    routes = endpoints(app.routes)
    assert len(routes) > 100
    assert not [r.path for r in routes if r.endpoint.__module__.startswith("app.demo")]
    assert not [r.path for r in routes if "simul" in r.path or "/demo" in r.path]
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    callers = [
        p for p in root.rglob("*.py") if "simulate_approval" in p.read_text() and p.parent.name != "demo"
    ]
    assert callers == []
    assert (
        client.post(f"{API}/legal-contracts/{contract_id}/submit", headers=real.admin.headers).status_code
        == 409
    )
    decision = client.post(
        f"{API}/legal-contracts/{contract_id}/decision",
        headers=direction.headers,
        json={"action": "APPROVE", "note": "Approbation directe"},
    )
    assert decision.status_code == 409 and status() == "DRAFT"

    # Commande `minefleet` : la seule qui approuve (demo seed) refuse une base qui porte une société réelle,
    # et aucune sous-commande DEMO ne vise un contrat existant.
    out = str(tmp_path / "c.tsv")
    assert main(["demo", "seed", "--profile", "qa", "--credentials-out", out]) == 3
    assert "non DEMO" in capsys.readouterr().err and status() == "DRAFT"
    from app.demo import cli as demo_cli

    sub = argparse.ArgumentParser().add_subparsers(dest="command")
    demo_cli.register(sub)
    demo_actions = sub.choices["demo"]._actions
    commands = next(a for a in demo_actions if isinstance(a, argparse._SubParsersAction)).choices
    assert set(commands) == {"seed", "verify", "live-feed", "reset-credentials", "recovery-plan"}

    # Appel direct au service : deux verrous indépendants (base dédiée, société DEMO).
    reviewer = _Actor(real.tenant_id, direction.user_id, "CUSTOMER", SystemClock())
    with pytest.raises(DemoRefused, match="non DEMO"):  # la base porte une société réelle
        simulate_approval(reviewer, contract_id)
    with dedicated_database(), pytest.raises(DemoRefused, match="société non DEMO"):  # verrou société seul
        simulate_approval(reviewer, contract_id)
    # Un compte DEMO ne peut pas viser le contrat d'une autre société (RLS et filtre tenant).
    tenants = _tenant_ids()
    demo_direction = _Actor(
        tenants["demo-bauxite"],
        uuid.UUID(
            str(
                _scalar(
                    tenants["demo-bauxite"],
                    "SELECT user_account_id FROM user_account WHERE tenant_id = :tenant AND email = :email",
                    email="direction@demo-bauxite.example.com",
                )
            )
        ),
        "CUSTOMER",
        SystemClock(),
    )
    with dedicated_database(), pytest.raises(DemoRefused, match="contrat absent"):
        simulate_approval(demo_direction, contract_id)
    assert status() == "DRAFT"
    events = _scalar(
        real.tenant_id,
        "SELECT count(*) FROM audit_event "
        "WHERE tenant_id = :tenant AND action = 'demo.contract.simulate_approval'",
    )
    assert events == 0


def test_simulated_approval_is_refused_in_production_and_to_the_draft_author(
    demo: generator.DemoReport, client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Défaut reproduit sur cedd11c : en production, un appel direct approuvait sans document un brouillon
    d'une société DEMO, et l'auteur du brouillon pouvait l'approuver lui-même."""
    from app.demo import contracts

    creds = {(c.role, c.site): c for c in demo.credentials if c.tenant == "demo-bauxite"}
    # TENANT_ADMIN : seul rôle qui crée ET examine un contrat ; sert à éprouver la règle des quatre yeux.
    admin = creds[("TENANT_ADMIN", None)]
    headers = api.login("demo-bauxite", admin.email, admin.password)
    site = next(
        s for s in client.get(f"{API}/sites", headers=headers).json()["items"] if s["code"] == "BOKE-MINE"
    )
    contract_id = _draft(client, headers, site["site_id"], f"DEMO-CT-P7-{uuid.uuid4().hex[:6]}")
    tenant_id = _tenant_ids()["demo-bauxite"]

    def actor(email: str) -> _Actor:
        user = _scalar(
            tenant_id,
            "SELECT user_account_id FROM user_account WHERE tenant_id = :tenant AND email = :email",
            email=email,
        )
        return _Actor(tenant_id, uuid.UUID(str(user)), "CUSTOMER", SystemClock())

    production = get_settings().model_copy(update={"env": "production"})
    monkeypatch.setattr(contracts, "get_settings", lambda: production, raising=False)
    with dedicated_database(), pytest.raises(DemoRefused, match="production"):
        contracts.simulate_approval(actor("direction@demo-bauxite.example.com"), contract_id)
    monkeypatch.undo()
    with dedicated_database(), pytest.raises(DemoRefused, match="même compte"):
        contracts.simulate_approval(actor(admin.email), contract_id)
    draft = _scalar(
        tenant_id,
        "SELECT status FROM legal_contract WHERE tenant_id = :tenant AND contract_id = :c",
        c=contract_id,
    )
    assert draft == "DRAFT"


def test_simulated_contracts_never_claim_a_document_or_a_malware_scan(demo: generator.DemoReport) -> None:
    """Rien ne prétend qu'un document a été déposé, vérifié ou analysé par l'antivirus : aucune ligne de
    justificatif, note et audit explicitement « simulés », aucun mot d'analyse dans les textes affichés."""
    from app.demo import contracts

    claims = ("antivirus", "analys", "scan", "vérifi", "signé", "signature électronique")
    for code, tenant_id in _tenant_ids().items():
        documents = _scalar(
            tenant_id, "SELECT count(*) FROM legal_contract_document WHERE tenant_id = :tenant"
        )
        assert documents == 0, code
        notes = _scalar(
            tenant_id,
            "SELECT string_agg(DISTINCT title || ' | ' || coalesce(review_note, '') || ' | ' "
            "|| counterparty_name, ' || ') FROM legal_contract "
            "WHERE tenant_id = :tenant AND reference LIKE 'DEMO-CT-%' AND status = 'APPROVED'",
        )
        assert notes and "approbation simulée" in str(notes) and contracts.SIMULATED_NOTE in str(notes)
        assert not [
            w for w in claims if w in str(notes).lower().replace(contracts.SIMULATED_NOTE.lower(), "")
        ]
        audit = _scalar(
            tenant_id,
            "SELECT string_agg(reason || ' ' || after_data::text, ' ') FROM audit_event "
            "WHERE tenant_id = :tenant AND action = 'demo.contract.simulate_approval'",
        )
        assert audit and '"simulated": true' in str(audit)
        assert not [w for w in ("antivirus", "malware", "scan") if w in str(audit).lower()], code
    assert "aucun document" in contracts.SIMULATED_NOTE and "aucune signature" in contracts.SIMULATED_NOTE


def test_map_shows_every_vehicle_type_of_the_dataset_and_parked_engines_never_move(
    demo: generator.DemoReport, client: TestClient, api: Api
) -> None:
    """#1001 sur le jeu DEMO : chaque catégorie d'engin du jeu a une position sur la carte (donc sa
    silhouette) ; les engins sans mission restent à l'arrêt et `demo live-feed` ne les fait jamais rouler."""
    import math
    from datetime import UTC, datetime, timedelta

    from app.demo import live

    # demo-tlm exclue : mots de passe renouvelés par test_reset_credentials_rotates_demo_passwords_only.
    for spec in TENANTS[:2]:
        ops = next(c for c in demo.credentials if c.tenant == spec.code and c.role == "OPS_MANAGER")
        headers = api.login(ops.tenant, ops.email, ops.password)
        vehicles = client.get(f"{API}/vehicles", headers=headers, params={"page_size": 200}).json()["items"]
        latest = client.get(f"{API}/vehicles/gps/latest", headers=headers)
        assert latest.status_code == 200, latest.text
        located = {p["vehicle_id"] for p in latest.json()}
        categories = {v["vehicle_category_id"] for v in vehicles}
        shown = {v["vehicle_category_id"] for v in vehicles if v["vehicle_id"] in located}
        assert categories == shown, spec.code
        assert len(categories) == len({line.category for line in spec.fleet}), spec.code
    tenants = _tenant_ids()
    for code, tenant_id in tenants.items():
        moving = _scalar(
            tenant_id,
            "SELECT count(*) FROM fleet_gps_position WHERE tenant_id = :tenant "
            "AND device_id LIKE 'DEMO-BAL-%' AND coalesce(speed_kmh, 0) > 0",
        )
        assert moving == 0, code
    with dedicated_database():
        emitters = live.prepare()
    haulers = [e for e in emitters if e.device_id.startswith("DEMO-TRK-")]
    beacons = [e for e in emitters if e.device_id.startswith("DEMO-BAL-")]
    assert haulers and len(haulers) + len(beacons) == len(emitters)
    assert all(e.parked is None for e in haulers)
    # Les balises sont réémises (signal frais à l'écran) à leur dernière position chargée, vitesse nulle.
    assert len(beacons) == sum(line.count for t in TENANTS for line in t.fleet if not line.hauls)
    now = datetime.now(UTC)
    for e in beacons:
        assert e.parked is not None
        points = {live.position(e, now + timedelta(minutes=m), now) for m in (0, 7, 31, 62)}
        assert points == {(e.parked[0], e.parked[1], 0.0)}, e.fleet_number
    # Écart entre balises d'un même site : leurs marqueurs ne se recouvrent pas sur la carte.
    for a, b in itertools.combinations(beacons, 2):
        if a.site_code == b.site_code:
            assert a.parked and b.parked
            dy = (a.parked[0] - b.parked[0]) * 111_320
            dx = (a.parked[1] - b.parked[1]) * 111_320 * math.cos(math.radians(a.parked[0]))
            assert math.hypot(dx, dy) > 500, (a.fleet_number, b.fleet_number)


def test_cli_seed_without_platform_admin_is_a_clear_refusal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path
) -> None:  # type: ignore[no-untyped-def]
    """Constat P7 : sur une base neuve sans PLATFORM_ADMIN, `demo seed` affichait une trace Python."""
    from app.seed import SeedRefused

    def refuse(**_: object) -> None:
        raise SeedRefused("aucun PLATFORM_ADMIN : exécuter d'abord `minefleet create-platform-admin`")

    monkeypatch.setattr(generator, "seed_demo", refuse)
    out = str(tmp_path / "c.tsv")
    assert main(["demo", "seed", "--profile", "qa", "--credentials-out", out]) == 3
    err = capsys.readouterr().err
    assert err.startswith("Refusé : aucun PLATFORM_ADMIN") and "Traceback" not in err
    assert not os.path.exists(out)
