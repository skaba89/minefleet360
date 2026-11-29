"""Integration checks for the mining vehicle profile approval lifecycle.

Four eyes on an ingested DRAFT (primary signature then independent counter-
signature), refusal paths (self review, already approved, unknown version or
vehicle) and the resolver preference: an approved version still inside its
validity window wins over a newer draft, an expired approval falls back.
"""

import uuid
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.authz.dependencies import Authorized
from app.authz.principal import Grant, Principal, evaluate
from app.core.clock import SystemClock
from app.core.db import new_session
from app.core.errors import AppError
from app.core.tenancy import set_tenant_context
from app.dispatch.mining_profile_approval import approve_vehicle_profile
from app.dispatch.mining_vehicle_profile_read import resolve_vehicle_profile
from tests.conftest import Api


def _auth(tenant, site, db, user_id, role="OPS_MANAGER") -> Authorized:
    principal = Principal(user_id, tenant.tenant_id, "CUSTOMER", uuid4(), (Grant(role, "SITE", site),))
    scope = evaluate(principal, "dispatch.readiness.approve")
    assert scope is not None
    return Authorized(principal, scope, db, SystemClock())


def _insert_profile(db, tenant, vehicle, version, *, gross_mass_kg=40000) -> uuid.UUID:
    profile_id = uuid4()
    db.execute(
        text(
            "INSERT INTO mining_vehicle_profile "
            "(profile_id, tenant_id, vehicle_id, version, tare_mass_kg, max_gross_mass_kg, "
            "height_mm, width_mm, length_mm, max_uphill_permille, max_downhill_permille, "
            "max_speed_kmh, provenance) "
            "VALUES (:p, :t, :v, :ver, 8000, :gross, 3200, 2400, 8000, 80, 60, 30, 'Synthetic survey')"
        ),
        {
            "p": profile_id,
            "t": tenant.tenant_id,
            "v": vehicle,
            "ver": version,
            "gross": gross_mass_kg,
        },
    )
    return profile_id


def _prepare(api: Api):
    tenant = api.tenant()
    site = tenant.sites["S1"]
    ops1 = api.user(tenant, "OPS_MANAGER", "SITE", "S1")
    ops2 = api.user(tenant, "OPS_MANAGER", "SITE", "S1")
    categories = api.client.get("/api/v1/vehicle-categories", headers=tenant.admin.headers)
    assert categories.status_code == 200, categories.text
    category = next(row for row in categories.json() if row["is_active"])
    created = api.client.post(
        "/api/v1/vehicles",
        headers=tenant.admin.headers,
        json={
            "site_id": str(site),
            "vehicle_category_id": category["vehicle_category_id"],
            "fleet_number": "PROFILE-1",
            "make": "Synthetic",
            "model": "Truck",
        },
    )
    assert created.status_code == 201, created.text
    vehicle = uuid.UUID(created.json()["vehicle_id"])
    return tenant, site, ops1, ops2, vehicle


def test_four_eyes_approval_lifecycle(api: Api):
    tenant, site, ops1, ops2, vehicle = _prepare(api)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        p1 = _insert_profile(db, tenant, vehicle, 1)
        db.commit()
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        auth1 = _auth(tenant, site, db, ops1.user_id)
        profile_id, status = approve_vehicle_profile(
            auth1,
            site_id=site,
            vehicle_id=vehicle,
            profile_id=p1,
            justification="Signature initiale du relevé technique",
            effective_until=None,
        )
        assert status == "DRAFT"
        db.commit()  # la 1re signature doit survivre à la transaction suivante du test
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        row = db.execute(
            text(
                "SELECT status, approved_by, approved_by_secondary, approved_at, justification"
                " FROM mining_vehicle_profile WHERE profile_id = :p"
            ),
            {"p": profile_id},
        ).one()
        assert row.status == "DRAFT"
        assert row.approved_by == ops1.user_id
        assert row.approved_by_secondary is None
        assert row.approved_at is None
        auth1b = _auth(tenant, site, db, ops1.user_id)
        with pytest.raises(AppError) as exc:
            approve_vehicle_profile(
                auth1b,
                site_id=site,
                vehicle_id=vehicle,
                profile_id=p1,
                justification="Contre-signature par le même compte",
                effective_until=None,
            )
        assert exc.value.code == "SELF_APPROVAL_FORBIDDEN"
        auth2 = _auth(tenant, site, db, ops2.user_id)
        expiry = datetime.now(UTC) + timedelta(days=90)
        profile_id, status = approve_vehicle_profile(
            auth2,
            site_id=site,
            vehicle_id=vehicle,
            profile_id=p1,
            justification="Relevé conforme au gabarit de la tronçonnée nord",
            effective_until=expiry,
        )
        assert status == "APPROVED"
        row = db.execute(
            text(
                "SELECT status, approved_by, approved_by_secondary, approved_at, effective_until"
                " FROM mining_vehicle_profile WHERE profile_id = :p"
            ),
            {"p": profile_id},
        ).one()
        assert row.status == "APPROVED"
        assert row.approved_by_secondary == ops2.user_id
        assert row.approved_at is not None
        assert row.effective_until is not None
        with pytest.raises(AppError) as exc:
            approve_vehicle_profile(
                auth2,
                site_id=site,
                vehicle_id=vehicle,
                profile_id=p1,
                justification="Troisième signature sur un profil déjà approuvé",
                effective_until=None,
            )
        assert exc.value.code == "CONFLICT"


def test_unknown_profile_and_vehicle_parked_elsewhere(api: Api):
    tenant, site, ops1, _ops2, vehicle = _prepare(api)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        auth = _auth(tenant, site, db, ops1.user_id)
        with pytest.raises(AppError) as exc:
            approve_vehicle_profile(
                auth,
                site_id=site,
                vehicle_id=vehicle,
                profile_id=uuid4(),
                justification="Profil de référence inexistant",
                effective_until=None,
            )
        assert exc.value.code == "NOT_FOUND"
        with pytest.raises(AppError) as exc:
            approve_vehicle_profile(
                auth,
                site_id=site,
                vehicle_id=uuid4(),
                profile_id=uuid4(),
                justification="Véhicule inconnu du tenant",
                effective_until=None,
            )
        assert exc.value.code == "NOT_FOUND"


def test_naive_expiry_is_rejected(api: Api):
    tenant, site, ops1, _ops2, vehicle = _prepare(api)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        p1 = _insert_profile(db, tenant, vehicle, 1)
        db.commit()
        auth = _auth(tenant, site, db, ops1.user_id)
        with pytest.raises(AppError) as exc:
            approve_vehicle_profile(
                auth,
                site_id=site,
                vehicle_id=vehicle,
                profile_id=p1,
                justification="Échéance sans fuseau",
                effective_until=datetime(2030, 1, 1),
            )
        assert exc.value.code == "VALIDATION_ERROR"


def test_resolver_prefers_valid_approval_then_falls_back(api: Api):
    tenant, site, ops1, ops2, vehicle = _prepare(api)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        p1 = _insert_profile(db, tenant, vehicle, 1, gross_mass_kg=40000)
        _insert_profile(db, tenant, vehicle, 2, gross_mass_kg=45000)
        db.commit()
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        auth1 = _auth(tenant, site, db, ops1.user_id)
        approve_vehicle_profile(
            auth1,
            site_id=site,
            vehicle_id=vehicle,
            profile_id=p1,
            justification="Signature initiale",
            effective_until=None,
        )
        db.commit()
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        auth2 = _auth(tenant, site, db, ops2.user_id)
        approve_vehicle_profile(
            auth2,
            site_id=site,
            vehicle_id=vehicle,
            profile_id=p1,
            justification="Contre-signature",
            effective_until=datetime.now(UTC) + timedelta(hours=2),
        )
        db.commit()
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        reader = _auth(tenant, site, db, ops1.user_id)
        profile = resolve_vehicle_profile(reader, site_id=site, vehicle_id=vehicle)
        assert profile.gross_mass_kg == 40000  # l'APPROVED valide gagne sur la DRAFT plus récente
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        db.execute(
            text(
                "UPDATE mining_vehicle_profile"
                " SET approved_at = now() - interval '3 hours',"
                " effective_until = now() - interval '1 hour'"
                " WHERE tenant_id = :t AND vehicle_id = :v AND version = 1"
            ),
            {"t": tenant.tenant_id, "v": vehicle},
        )
        db.commit()
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        reader = _auth(tenant, site, db, ops1.user_id)
        profile = resolve_vehicle_profile(reader, site_id=site, vehicle_id=vehicle)
        assert profile.gross_mass_kg == 45000  # échéance passée : retombée sur la DRAFT la plus récente
