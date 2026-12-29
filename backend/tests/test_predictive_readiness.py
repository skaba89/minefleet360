"""Données prédictives disponibles (P12-16), PostgreSQL réel : isolation société, droits par site, IDOR.

Le service ne prédit rien ; ces tests vérifient qu'il ne lit que les données autorisées et qu'il ne compte
comme étiquette que les pannes correctives clôturées avec un diagnostic.
"""

import random
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.authz.dependencies import Authorized
from app.authz.principal import Grant, Principal, evaluate
from app.core.clock import FrozenClock
from app.core.config import get_settings
from app.core.db import new_session
from app.core.errors import AppError
from app.core.tenancy import set_tenant_context
from app.maintenance.predictive_readiness import STATUS_DATA_ABSENT, predictive_readiness
from tests.conftest import Api, TenantFixture
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _sql(t: TenantFixture, statements: list[tuple[str, dict[str, object]]]) -> None:
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
            for statement, params in statements:
                conn.execute(text(statement), params)
    finally:
        engine.dispose()


def _order(
    t: TenantFixture,
    vehicle: str,
    site: str,
    *,
    symptom: str = "ENGINE",
    days_ago: float,
    status: str = "CLOSED",
    diagnosis: str | None = "Diagnostic fictif",
    kind: str = "CORRECTIVE",
) -> tuple[str, dict[str, object]]:
    reported = NOW - timedelta(days=days_ago)
    closed = reported + timedelta(hours=4) if status == "CLOSED" else None
    return (
        "INSERT INTO work_order (tenant_id, number, site_id, vehicle_id, kind, priority, symptom_code, "
        "status, status_reason, assigned_to, diagnosis, reported_at, reported_by, closed_at, closed_by) "
        "VALUES (:t, :n, :s, :v, :k, 'NORMAL', :sym, :st, :reason, :assignee, :diag, :rep, :by, :closed, "
        ":closed_by)",
        {
            "t": str(t.tenant_id),
            "n": random.randint(100_000, 2_000_000_000),
            "s": str(t.sites[site]),
            "v": vehicle,
            "k": kind,
            "sym": symptom,
            "st": status,
            "reason": "Motif fictif" if status in ("REJECTED", "CANCELLED") else None,
            "assignee": str(t.admin.user_id) if status == "CLOSED" else None,
            "diag": diagnosis,
            "rep": reported,
            "by": str(t.admin.user_id),
            "closed": closed,
            "closed_by": str(t.admin.user_id) if closed else None,
        },
    )


def _reading(
    t: TenantFixture, vehicle: str, site: str, days_ago: float, value: float
) -> tuple[str, dict[str, object]]:
    return (
        "INSERT INTO vehicle_meter_reading (tenant_id, vehicle_id, site_id, meter_kind, value, read_at, "
        "recorded_by) VALUES (:t, :v, :s, 'HOUR_METER', :val, :at, :by)",
        {
            "t": str(t.tenant_id),
            "v": vehicle,
            "s": str(t.sites[site]),
            "val": value,
            "at": NOW - timedelta(days=days_ago),
            "by": str(t.admin.user_id),
        },
    )


def _assess(t: TenantFixture, role: str, site: str | None = None, target: uuid.UUID | None = None):  # type: ignore[no-untyped-def]
    grant = Grant(role, "SITE" if site else "TENANT", t.sites[site] if site else None)
    principal = Principal(t.admin.user_id, t.tenant_id, "CUSTOMER", t.admin.user_id, (grant,))
    scope = evaluate(principal, "maintenance.reliability.read")
    if scope is None:
        return None
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        return predictive_readiness(Authorized(principal, scope, db, FrozenClock(NOW)), target)


@pytest.fixture
def data(client: TestClient, api: Api, w: World) -> dict[str, str]:  # noqa: F811
    t = w.t
    v1, v2, v3 = _vehicle(client, w, "S1"), _vehicle(client, w, "S1"), _vehicle(client, w, "S2")
    _sql(
        t,
        [
            # S1 : 2 étiquettes ENGINE (v1, v2), 1 BRAKES non diagnostiquée, 1 en cours, 1 annulée,
            # 1 préventif, 1 panne postérieure au cutoff (ignorée).
            _order(t, v1, "S1", days_ago=400),
            _order(t, v2, "S1", days_ago=100),
            _order(t, v1, "S1", symptom="BRAKES", days_ago=50, diagnosis="   "),
            _order(t, v2, "S1", days_ago=10, status="REQUESTED", diagnosis=None),
            _order(t, v1, "S1", days_ago=20, status="CANCELLED"),
            _order(t, v1, "S1", days_ago=30, kind="PREVENTIVE", symptom="SERVICE"),
            _order(t, v1, "S1", days_ago=-5),
            # S2 : 1 étiquette, plus ancienne que tout S1.
            _order(t, v3, "S2", symptom="HYDRAULICS", days_ago=500),
            # Horamètre : v1 relevé chaque semaine, v2 tous les 10 jours, v3 jamais.
            *[_reading(t, v1, "S1", 7 * k, 1000 - 50 * k) for k in range(5)],
            *[_reading(t, v2, "S1", 10 * k, 800 - 40 * k) for k in range(3)],
        ],
    )
    return {"v1": v1, "v2": v2, "v3": v3}


def test_tenant_wide_reader_sees_all_sites_with_explicit_counts(
    api: Api,
    w: World,  # noqa: F811
    data: dict[str, str],
) -> None:
    result = _assess(w.t, "OPS_MANAGER")
    assert result.status == STATUS_DATA_ABSENT and result.model_available is False
    assert result.reported_failures == 5  # 4 sur S1 (hors annulée, préventif, futur) + 1 sur S2
    assert result.labelled_failures == 3
    assert result.vehicles_in_scope == 3 and result.vehicles_with_labels == 3
    assert result.regular_meter_vehicles == 1  # v2 (10 jours) et v3 (aucun relevé) ne sont pas réguliers
    assert result.history_days == 500
    symptoms = {s.symptom_code: (s.reported, s.labelled) for s in result.by_symptom}
    assert symptoms == {"ENGINE": (3, 2), "BRAKES": (1, 0), "HYDRAULICS": (1, 1)}


def test_site_scoped_reader_only_sees_its_site(api: Api, w: World, data: dict[str, str]) -> None:  # noqa: F811
    result = _assess(w.t, "WORKSHOP_CHIEF", site="S1")
    assert result.vehicles_in_scope == 2
    assert {s.symptom_code for s in result.by_symptom} == {"ENGINE", "BRAKES"}
    assert result.history_days == 400  # la panne S2 (500 jours) n'est pas lue


def test_site_filter_and_idor(api: Api, w: World, data: dict[str, str]) -> None:  # noqa: F811
    s2 = _assess(w.t, "OPS_MANAGER", target=w.t.sites["S2"])
    assert s2.vehicles_in_scope == 1 and s2.labelled_failures == 1
    # Site hors portée pour un chef d'atelier de S1 : 404 indiscernable.
    with pytest.raises(AppError) as hidden:
        _assess(w.t, "WORKSHOP_CHIEF", site="S1", target=w.t.sites["S2"])
    assert hidden.value.code == "NOT_FOUND"
    # Site inconnu : même réponse.
    with pytest.raises(AppError) as unknown:
        _assess(w.t, "OPS_MANAGER", target=uuid.uuid4())
    assert unknown.value.code == "NOT_FOUND"


def test_other_tenant_data_never_leaks(api: Api, w: World, data: dict[str, str]) -> None:  # noqa: F811
    other = api.tenant()
    empty = _assess(other, "OPS_MANAGER")
    assert empty.reported_failures == 0 and empty.vehicles_in_scope == 0 and empty.history_start is None
    # Le site d'une autre société, demandé explicitement, est introuvable.
    with pytest.raises(AppError) as foreign:
        _assess(other, "OPS_MANAGER", target=w.t.sites["S1"])
    assert foreign.value.code == "NOT_FOUND"


def test_roles_without_reliability_read_have_no_scope(api: Api, w: World) -> None:  # noqa: F811
    assert _assess(w.t, "DISPATCHER", site="S1") is None
    assert _assess(w.t, "MECHANIC", site="S1") is None


def test_wrong_permission_scope_is_refused(api: Api, w: World) -> None:  # noqa: F811
    t = w.t
    principal = Principal(
        t.admin.user_id, t.tenant_id, "CUSTOMER", t.admin.user_id, (Grant("OPS_MANAGER", "TENANT", None),)
    )
    scope = evaluate(principal, "fuel.stock.read")
    assert scope is not None
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        with pytest.raises(AppError) as refused:
            predictive_readiness(Authorized(principal, scope, db, FrozenClock(NOW)))
    assert refused.value.code == "PERMISSION_DENIED"


def test_regular_readings_then_abandoned_is_not_regular() -> None:
    """Décision D6 (29-12) : relevé chaque semaine deux mois durant, puis rien depuis 30 jours → écarté."""
    from app.maintenance.predictive_readiness import (
        ReadinessFacts,
        ReadinessParameters,
        VehicleMeters,
        assess,
    )

    cutoff = datetime(2026, 12, 29, tzinfo=UTC)
    weekly_recent = tuple(cutoff - timedelta(days=7 * k + 1) for k in range(8))
    weekly_abandoned = tuple(cutoff - timedelta(days=30 + 7 * k) for k in range(8))
    facts = ReadinessFacts(
        cutoff=cutoff,
        vehicles=(
            VehicleMeters(uuid.uuid4(), True, weekly_recent),
            VehicleMeters(uuid.uuid4(), True, weekly_abandoned),
        ),
    )
    result = assess(facts)
    assert result.regular_meter_vehicles == 1
    regularity = next(c for c in result.criteria if c.code == "METER_REGULARITY")
    assert regularity.value == Decimal("0.500") and regularity.met is False
    assert "1 écartés pour relevé trop ancien" in regularity.reason
    # Limite exacte : dernier relevé à 14 jours pile = encore régulier ; paramètre refusé sous 1.
    at_limit = tuple(cutoff - timedelta(days=14 + 7 * k) for k in range(8))
    edge = assess(ReadinessFacts(cutoff=cutoff, vehicles=(VehicleMeters(uuid.uuid4(), True, at_limit),)))
    assert edge.regular_meter_vehicles == 1
    with pytest.raises(ValueError, match="max_last_reading_age_days"):
        ReadinessParameters(max_last_reading_age_days=0)
