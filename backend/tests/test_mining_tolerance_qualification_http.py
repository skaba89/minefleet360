"""HTTP contracts of the survey tolerance qualification lifecycle (Phase 11).

The services carry the depth (four eyes, independence, concurrency, historical
binding); these checks pin the HTTP surface: propose 201, four-eyes approval,
retirement and its effect on new reports, site listing with every status,
isolation (foreign indistinguishable from missing) and the full readiness loop
closed over HTTP: propose → approve → record.
"""

from datetime import date, timedelta
from uuid import UUID, uuid4

from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import API, Api

_BODY = {
    "tolerance_m": 2.0,
    "survey_source": "Campagne topographique 2026-11",
    "measurement_method": "GNSS RTK",
    "instrument_precision_m": 0.05,
    "referential_version": "topo-ref-v3",
    "justification": "Levé périmétrique du réseau d'haulage",
}


def _base(api: Api):
    """Tenant with personas for the lifecycle and one draft survey (clean graph)
    so the end-to-end report recording can run over HTTP."""
    tenant = api.tenant()
    site = tenant.sites["S1"]
    ops = api.user(tenant, "OPS_MANAGER", "SITE", site="S1")
    hse = api.user(tenant, "HSE", "SITE", site="S1")
    dispatcher = api.user(tenant, "DISPATCHER", "SITE", site="S1")
    driver = api.user(tenant, "DRIVER", "SITE", site="S1")
    revision = uuid4()
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        params = {"t": tenant.tenant_id, "s": site, "r": revision}
        db.execute(
            text(
                "INSERT INTO mining_route_revision (tenant_id, site_id, revision_id, version, provenance) "
                "VALUES (:t, :s, :r, 1, 'Synthetic survey')"
            ),
            params,
        )
        for key, longitude in (("a", -13.5), ("b", -13.499)):
            params[key] = uuid4()
            db.execute(
                text(
                    "INSERT INTO mining_route_node (tenant_id, site_id, revision_id, node_id, "
                    "position, provenance) "
                    "VALUES (:t, :s, :r, :node, ST_SetSRID(ST_Point(:lon, 9.5), 4326), 'Synthetic survey')"
                ),
                {**params, "node": params[key], "lon": longitude},
            )
        params["segment"] = uuid4()
        db.execute(
            text(
                "INSERT INTO mining_route_segment (tenant_id, site_id, revision_id, segment_id, "
                "origin_id, destination_id, path, distance_m, duration_seconds, provenance) "
                "SELECT :t, :s, :r, :segment, a.node_id, b.node_id, ST_MakeLine(a.position,b.position), "
                "110, 20, 'Synthetic survey' FROM mining_route_node a, mining_route_node b "
                "WHERE a.node_id = :a AND b.node_id = :b"
            ),
            params,
        )
        db.execute(
            text(
                "INSERT INTO mining_road_restriction (tenant_id, site_id, revision_id, segment_id, "
                "max_gross_mass_kg, max_speed_kmh, max_height_mm, max_width_mm, max_length_mm, "
                "uphill_permille, downhill_permille, provenance) "
                "VALUES (:t, :s, :r, :segment, 40000, 30, 4500, 3500, 13000, 80, 60, 'Synthetic survey')"
            ),
            params,
        )
        category = db.execute(
            text(
                "SELECT vehicle_category_id FROM vehicle_category WHERE tenant_id = :t AND is_active "
                "ORDER BY vehicle_category_id LIMIT 1"
            ),
            params,
        ).scalar_one()
        db.execute(
            text(
                "INSERT INTO mining_road_allowed_category (tenant_id, site_id, revision_id, segment_id, "
                "vehicle_category_id) VALUES (:t, :s, :r, :segment, :category)"
            ),
            {**params, "category": category},
        )
        db.commit()
    return tenant, site, revision, ops, hse, dispatcher, driver


def _propose(client, headers, site: UUID, responsible: UUID, **overrides):  # type: ignore[no-untyped-def]
    body = {
        **_BODY,
        "surveyed_on": (date.today() - timedelta(days=1)).isoformat(),
        "responsible_user_id": str(responsible),
        **overrides,
    }
    return client.post(f"{API}/sites/{site}/mining/tolerance-qualifications", headers=headers, json=body)


def _approve(client, headers, site: UUID, qualification: UUID):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/sites/{site}/mining/tolerance-qualifications/{qualification}/approve", headers=headers
    )


def test_propose_list_and_audit(api: Api) -> None:
    tenant, site, _revision, ops, _hse, dispatcher, driver = _base(api)
    before = api.client.get(f"{API}/audit-events", headers=tenant.admin.headers).json()["total"]
    resp = _propose(api.client, ops.headers, site, ops.user_id)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "PROPOSED" and body["qualification_id"]
    after = api.client.get(f"{API}/audit-events", headers=tenant.admin.headers).json()["total"]
    assert after == before + 1
    listing = api.client.get(
        f"{API}/sites/{site}/mining/tolerance-qualifications", headers=dispatcher.headers
    )
    assert listing.status_code == 200, listing.text
    rows = listing.json()
    assert [row["status"] for row in rows] == ["PROPOSED"]
    assert rows[0]["proposed_by"] == str(ops.user_id) and rows[0]["approved_by"] is None
    # Un rôle sans readiness.read est refusé ; HSE ne peut pas proposer (readiness.record).
    refused = api.client.get(f"{API}/sites/{site}/mining/tolerance-qualifications", headers=driver.headers)
    assert refused.status_code == 403 and refused.json()["code"] == "PERMISSION_DENIED"
    hse_propose = _propose(api.client, api.user(tenant, "HSE", "SITE", site="S1").headers, site, ops.user_id)
    assert hse_propose.status_code == 403 and hse_propose.json()["code"] == "PERMISSION_DENIED"


def test_approve_four_eyes_and_concurrency(api: Api) -> None:
    _tenant, site, _revision, ops, hse, _dispatcher, _driver = _base(api)
    qualification = _propose(api.client, ops.headers, site, ops.user_id).json()["qualification_id"]
    # Le proposeur ne peut pas approuver sa propre proposition.
    self_approval = _approve(api.client, ops.headers, site, qualification)
    assert self_approval.status_code == 422
    assert self_approval.json()["code"] == "SELF_APPROVAL_FORBIDDEN"
    # Le responsable du levé non plus (indépendance du service).
    responsible = _propose(api.client, ops.headers, site, hse.user_id).json()["qualification_id"]
    assert _approve(api.client, hse.headers, site, responsible).status_code == 422
    # Un tiers indépendant approuve.
    approved = _approve(api.client, hse.headers, site, qualification)
    assert approved.status_code == 200, approved.text
    assert approved.json() == {"qualification_id": qualification, "status": "APPROVED"}
    # Une seconde approbation est un conflit d'état, pas un succès.
    again = _approve(api.client, hse.headers, site, qualification)
    assert again.status_code == 409 and again.json()["code"] == "CONFLICT"
    listing = api.client.get(f"{API}/sites/{site}/mining/tolerance-qualifications", headers=ops.headers)
    rows = {row["qualification_id"]: row for row in listing.json()}
    assert rows[qualification]["approved_by"] == str(hse.user_id)


def test_retire_blocks_new_reports(api: Api) -> None:
    tenant, site, revision, ops, hse, dispatcher, _driver = _base(api)
    qualification = _propose(api.client, ops.headers, site, ops.user_id).json()["qualification_id"]
    assert _approve(api.client, hse.headers, site, qualification).status_code == 200
    # Un identifiant inconnu ou étranger est introuvable.
    missing = api.client.post(
        f"{API}/sites/{site}/mining/tolerance-qualifications/{uuid4()}/retire", headers=ops.headers
    )
    assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"
    other = api.tenant()
    foreign_ops = api.user(other, "OPS_MANAGER", "TENANT")
    foreign = api.client.post(
        f"{API}/sites/{site}/mining/tolerance-qualifications/{qualification}/retire",
        headers=foreign_ops.headers,
    )
    assert foreign.status_code == 404 and foreign.json()["code"] == "NOT_FOUND"
    # Retrait puis double retrait : conflit d'état.
    retired = api.client.post(
        f"{API}/sites/{site}/mining/tolerance-qualifications/{qualification}/retire",
        headers=dispatcher.headers,
    )
    assert retired.status_code == 200 and retired.json()["status"] == "RETIRED"
    again = api.client.post(
        f"{API}/sites/{site}/mining/tolerance-qualifications/{qualification}/retire", headers=ops.headers
    )
    assert again.status_code == 409 and again.json()["code"] == "CONFLICT"
    # Un rapport nouveau ne peut plus référencer une qualification retirée : 409.
    report = api.client.post(
        f"{API}/sites/{site}/mining/revisions/{revision}/readiness-reports",
        headers=ops.headers,
        json={"tolerance_m": 2.0, "tolerance_qualification_id": qualification},
    )
    assert report.status_code == 409 and report.json()["code"] == "CONFLICT"
    # Le site d'un autre tenant est introuvable pour la liste (isolation).
    foreign_list = api.client.get(
        f"{API}/sites/{tenant.sites['S1']}/mining/tolerance-qualifications", headers=foreign_ops.headers
    )
    assert foreign_list.status_code == 404 and foreign_list.json()["code"] == "NOT_FOUND"


def test_propose_and_list_validation(api: Api) -> None:
    tenant, site, _revision, ops, _hse, _dispatcher, _driver = _base(api)
    negative = _propose(api.client, ops.headers, site, ops.user_id, tolerance_m=-1.0)
    assert negative.status_code == 422 and negative.json()["code"] == "VALIDATION_ERROR"
    future = _propose(
        api.client,
        ops.headers,
        site,
        ops.user_id,
        surveyed_on=(date.today() + timedelta(days=1)).isoformat(),
    )
    assert future.status_code == 422 and future.json()["code"] == "VALIDATION_ERROR"
    unknown_responsible = _propose(api.client, ops.headers, site, uuid4())
    assert unknown_responsible.status_code == 404 and unknown_responsible.json()["code"] == "NOT_FOUND"
    zero_limit = api.client.get(
        f"{API}/sites/{site}/mining/tolerance-qualifications", headers=ops.headers, params={"limit": 0}
    )
    assert zero_limit.status_code == 422 and zero_limit.json()["code"] == "VALIDATION_ERROR"
    # Site inconnu : indiscernable d'un site étranger (isolation ST-02) — un
    # persona de portée SITE est d'abord refusé par la portée (403), c'est le
    # persona TENANT qui révèle le 404 du site introuvable.
    unknown_site = api.client.get(
        f"{API}/sites/{uuid4()}/mining/tolerance-qualifications", headers=tenant.admin.headers
    )
    assert unknown_site.status_code == 404 and unknown_site.json()["code"] == "NOT_FOUND"


def test_surveyors_picker_for_the_propose_form(api: Api) -> None:
    tenant, site, _revision, ops, hse, dispatcher, driver = _base(api)
    listing = api.client.get(f"{API}/sites/{site}/mining/surveyors", headers=dispatcher.headers)
    assert listing.status_code == 200, listing.text
    names = {row["user_account_id"]: row["display_name"] for row in listing.json()}
    assert str(ops.user_id) in names and str(hse.user_id) in names
    # Sans readiness.read : refus de permission.
    refused = api.client.get(f"{API}/sites/{site}/mining/surveyors", headers=driver.headers)
    assert refused.status_code == 403 and refused.json()["code"] == "PERMISSION_DENIED"
    # Site inconnu : indiscernable d'un site étranger (persona TENANT_ADMIN).
    unknown = api.client.get(f"{API}/sites/{uuid4()}/mining/surveyors", headers=tenant.admin.headers)
    assert unknown.status_code == 404 and unknown.json()["code"] == "NOT_FOUND"


def test_full_readiness_loop_over_http(api: Api) -> None:
    _tenant, site, revision, ops, hse, _dispatcher, _driver = _base(api)
    qualification = _propose(api.client, ops.headers, site, ops.user_id).json()["qualification_id"]
    assert _approve(api.client, hse.headers, site, qualification).status_code == 200
    report = api.client.post(
        f"{API}/sites/{site}/mining/revisions/{revision}/readiness-reports",
        headers=ops.headers,
        json={"tolerance_m": 2.0, "tolerance_qualification_id": qualification},
    )
    assert report.status_code == 201, report.text
    detail = api.client.get(
        f"{API}/sites/{site}/mining/revisions/{revision}/readiness-reports/"
        f"{report.json()['summary']['report_id']}",
        headers=hse.headers,
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["summary"]["tolerance_qualification_id"] == str(qualification)
