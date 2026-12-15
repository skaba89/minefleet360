"""Contrôles de qualité des données (P05-B) : constats en lecture seule, sans score ni correction.

Chaque contrôle exige la permission de lecture de son module, sur les sites de cette permission. Une requête
désigne les lignes examinées et le critère « à revoir » ; aucune donnée n'est modifiée ni recopiée.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Row, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.data_quality.schemas import CheckCode, QualityCheck, QualityExample, QualityReport

EXAMPLES = 5


@dataclass(frozen=True)
class Check:
    code: CheckCode
    domain: Literal["FLEET", "DISPATCH", "GPS", "IOT"]
    permission: str
    period_bound: bool
    # Colonnes imposées : entity_id, reference, site_id, failing. Texte constant, jamais composé d'une saisie.
    source: str
    # Tables lues (provenance historisée) et version de la règle, à incrémenter si `source` change de sens.
    data_source: str
    version: int = 1


_VEHICLES = "FROM vehicle v WHERE v.tenant_id = :tenant AND v.status <> 'RETIRED'"
# Un engin dont la catégorie n'a aucun compteur ne peut pas être relevé : il n'est pas examiné.
_HAS_METER = (
    "EXISTS (SELECT 1 FROM vehicle_category c WHERE c.tenant_id = v.tenant_id "
    "AND c.vehicle_category_id = v.vehicle_category_id AND (c.has_odometer OR c.has_hour_meter))"
)
_HAS_READING = (
    "EXISTS (SELECT 1 FROM vehicle_meter_reading r WHERE r.tenant_id = v.tenant_id "
    "AND r.vehicle_id = v.vehicle_id"
)

CHECKS: tuple[Check, ...] = (
    Check(
        "VEHICLE_WITHOUT_METER_READING",
        "FLEET",
        "fleet.meter.read",
        False,
        "SELECT v.vehicle_id AS entity_id, v.fleet_number AS reference, v.site_id, "
        f"NOT {_HAS_READING}) AS failing {_VEHICLES} AND {_HAS_METER}",
        "vehicle, vehicle_category, vehicle_meter_reading",
    ),
    # Seuls les engins déjà relevés : l'absence totale de relevé est le contrôle précédent.
    Check(
        "VEHICLE_METER_READING_STALE",
        "FLEET",
        "fleet.meter.read",
        True,
        "SELECT v.vehicle_id AS entity_id, v.fleet_number AS reference, v.site_id, "
        f"NOT {_HAS_READING} AND r.read_at >= :start) AS failing {_VEHICLES} AND {_HAS_METER} "
        f"AND {_HAS_READING})",
        "vehicle, vehicle_category, vehicle_meter_reading",
    ),
    Check(
        "VEHICLE_WITHOUT_RATED_PAYLOAD",
        "FLEET",
        "fleet.vehicle.read",
        False,
        "SELECT v.vehicle_id AS entity_id, v.fleet_number AS reference, v.site_id, "
        f"v.rated_payload_kg IS NULL AS failing {_VEHICLES}",
        "vehicle",
    ),
    Check(
        "WEIGHING_ENTERED_MANUALLY",
        "DISPATCH",
        "dispatch.weighing.read",
        True,
        "SELECT w.weighing_ticket_id AS entity_id, w.ticket_number AS reference, w.site_id, "
        "w.source = 'MANUAL_DEGRADED' AS failing FROM weighing_ticket w "
        "WHERE w.tenant_id = :tenant AND w.weighed_at >= :start AND w.weighed_at <= :now "
        "AND NOT EXISTS (SELECT 1 FROM weighing_ticket_decision d WHERE d.tenant_id = w.tenant_id "
        "AND d.weighing_ticket_id = w.weighing_ticket_id AND d.decision = 'VOIDED')",
        "weighing_ticket, weighing_ticket_decision",
    ),
    # Par engin et non par point : un boîtier mal réglé compte une fois, quel que soit son débit.
    Check(
        "GPS_CLOCK_SUSPECT",
        "GPS",
        "fleet.vehicle.read",
        True,
        "SELECT v.vehicle_id AS entity_id, v.fleet_number AS reference, p.site_id, "
        "bool_or(p.clock_skew_suspect IS TRUE) AS failing FROM fleet_gps_position p JOIN vehicle v "
        "ON v.tenant_id = p.tenant_id AND v.vehicle_id = p.vehicle_id "
        "WHERE p.tenant_id = :tenant AND p.received_at >= :start AND p.received_at <= :now "
        "GROUP BY v.vehicle_id, v.fleet_number, p.site_id",
        "fleet_gps_position, vehicle",
    ),
    Check(
        "PHYSICAL_SENSOR_WITHOUT_WHEEL",
        "IOT",
        "iot.registry.read",
        False,
        "SELECT s.sensor_id AS entity_id, s.external_id AS reference, s.site_id, "
        "NOT EXISTS (SELECT 1 FROM iot_wheel_binding b WHERE b.tenant_id = s.tenant_id "
        "AND b.sensor_id = s.sensor_id AND b.site_id = s.site_id AND b.valid_from <= :now "
        "AND (b.valid_to IS NULL OR b.valid_to > :now)) AS failing FROM iot_sensor s "
        "WHERE s.tenant_id = :tenant AND s.source_kind = 'PHYSICAL' AND s.status <> 'RETIRED'",
        "iot_sensor, iot_wheel_binding",
    ),
)


def measure(
    db: Session,
    check: Check,
    *,
    tenant_id: UUID,
    sites: list[UUID] | None,
    start: datetime,
    now: datetime,
    examples: int = EXAMPLES,
) -> Sequence[Row[Any]]:
    """Compteurs et exemples d'un contrôle ; `sites` à None : toute la société (portée déjà vérifiée)."""
    params = {"tenant": tenant_id, "start": start, "now": now, "sites": sites, "examples": examples}
    # Une seule instruction : compteurs et exemples décrivent le même état de la base.
    return db.execute(
        text(
            f"WITH source AS ({check.source}), "  # noqa: S608 - textes constants de CHECKS
            "scoped AS (SELECT * FROM source WHERE :sites IS NULL OR site_id = ANY(:sites)), "
            "totals AS (SELECT count(*) AS examined, count(*) FILTER (WHERE failing) AS to_review "
            "FROM scoped) "
            "SELECT t.examined, t.to_review, e.entity_id, e.reference, e.site_id FROM totals t "
            "LEFT JOIN LATERAL (SELECT entity_id, reference, site_id FROM scoped WHERE failing "
            "ORDER BY reference, entity_id LIMIT :examples) e ON true ORDER BY e.reference, e.entity_id"
        ).bindparams(bindparam("sites", type_=ARRAY(PG_UUID(as_uuid=True)))),
        params,
    ).all()


def build_report(auth: Authorized, *, site_id: UUID | None, period_days: int) -> QualityReport:
    if site_id is not None and not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    now = auth.clock.now()
    start = now - timedelta(days=period_days)
    checks: list[QualityCheck] = []
    not_authorized: list[CheckCode] = []
    for check in CHECKS:
        scope = evaluate(auth.principal, check.permission)
        if scope is None or (site_id is not None and not scope.covers_site(site_id)):
            not_authorized.append(check.code)
            continue
        sites = [site_id] if site_id is not None else None if scope.tenant_wide else sorted(scope.site_ids)
        rows = measure(auth.db, check, tenant_id=auth.tenant_id, sites=sites, start=start, now=now)
        examined, to_review = rows[0].examined, rows[0].to_review
        checks.append(
            QualityCheck(
                code=check.code,
                domain=check.domain,
                period_bound=check.period_bound,
                examined=examined,
                to_review=to_review,
                status="NO_DATA" if examined == 0 else "TO_REVIEW" if to_review else "CLEAR",
                examples=[
                    QualityExample(entity_id=row.entity_id, reference=row.reference, site_id=row.site_id)
                    for row in rows
                    if row.entity_id is not None
                ],
            )
        )
    return QualityReport(
        generated_at=now,
        period_start=start,
        period_days=period_days,
        checks=checks,
        not_authorized=not_authorized,
    )
