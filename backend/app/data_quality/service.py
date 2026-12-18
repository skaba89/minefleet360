"""Contrôles de qualité des données (P05-B) : constats en lecture seule, sans score ni correction.

Chaque contrôle exige la permission de lecture de son module, sur les sites de cette permission. Une requête
désigne les lignes examinées et le critère « à revoir » ; aucune donnée n'est modifiée ni recopiée.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Row, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.data_quality import thresholds
from app.data_quality.schemas import (
    CheckCode,
    Domain,
    QualityAppliedParameter,
    QualityCheck,
    QualityExample,
    QualityReport,
)

EXAMPLES = 5


@dataclass(frozen=True)
class Check:
    code: CheckCode
    domain: Domain
    permission: str
    period_bound: bool
    # Colonnes imposées : entity_id, reference, site_id, failing. Texte constant, jamais composé d'une saisie.
    source: str
    # Tables lues (provenance historisée) et version de la règle, à incrémenter si `source` change de sens.
    data_source: str
    version: int = 1
    # Règle en clair, renvoyée avec chaque anomalie (lignage) : ce qui est examiné et quand c'est « à
    # revoir ».
    rule: str = ""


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
        rule="Engin non réformé, de catégorie à compteur, sans aucun relevé de compteur.",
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
        rule="Engin déjà relevé, de catégorie à compteur, sans relevé de compteur pendant la période.",
    ),
    Check(
        "VEHICLE_WITHOUT_RATED_PAYLOAD",
        "FLEET",
        "fleet.vehicle.read",
        False,
        "SELECT v.vehicle_id AS entity_id, v.fleet_number AS reference, v.site_id, "
        f"v.rated_payload_kg IS NULL AS failing {_VEHICLES}",
        "vehicle",
        rule="Engin non réformé sans charge utile renseignée : surcharge non détectable.",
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
        rule="Bon de pesée non annulé de la période, saisi à la main en mode dégradé.",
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
        rule="Engin dont au moins une position reçue sur la période a une horloge suspecte.",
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
        rule="Capteur physique non retiré sans roue associée à l'instant du contrôle.",
    ),
    # --- Contrôles croisés entre domaines (FINAL99 P9-08) : règles déterministes, aucun score. -------------
    # Une rotation terminée assez longtemps avant la fin de période doit avoir une pesée non annulée.
    Check(
        "ROTATION_COMPLETED_WITHOUT_WEIGHING",
        "DISPATCH",
        "dispatch.weighing.read",
        True,
        "SELECT r.rotation_id AS entity_id, v.fleet_number || ' · rotation ' || r.sequence || ' · ' || "
        "to_char(r.unloaded_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') || ' UTC' AS reference, m.site_id, "
        "NOT EXISTS (SELECT 1 FROM weighing_ticket w WHERE w.tenant_id = r.tenant_id "
        "AND w.rotation_id = r.rotation_id AND NOT EXISTS (SELECT 1 FROM weighing_ticket_decision d "
        "WHERE d.tenant_id = w.tenant_id AND d.weighing_ticket_id = w.weighing_ticket_id "
        "AND d.decision = 'VOIDED')) AS failing FROM rotation r JOIN mission m ON m.tenant_id = r.tenant_id "
        "AND m.mission_id = r.mission_id JOIN vehicle v ON v.tenant_id = r.tenant_id "
        "AND v.vehicle_id = r.vehicle_id WHERE r.tenant_id = :tenant AND r.status = 'COMPLETED' "
        "AND r.unloaded_at >= :start AND r.unloaded_at <= :now - :grace_hours * interval '1 hour'",
        "rotation, mission, vehicle, weighing_ticket, weighing_ticket_decision",
        rule=(
            "Rotation terminée (déchargée) sur la période, au moins « grace_hours » avant la fin de période, "
            "sans aucun bon de pesée non annulé."
        ),
    ),
    # L'API refuse de terminer une mission sans rotation terminée : ce contrôle garde l'invariant contre les
    # imports, reprises et écritures directes.
    Check(
        "MISSION_COMPLETED_WITHOUT_ROTATION",
        "DISPATCH",
        "dispatch.mission.read",
        True,
        "SELECT m.mission_id AS entity_id, v.fleet_number || ' · mission du ' || "
        "to_char(m.planned_start AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') || ' UTC' AS reference, "
        "m.site_id, "
        "NOT EXISTS (SELECT 1 FROM rotation r WHERE r.tenant_id = m.tenant_id AND r.mission_id = "
        "m.mission_id "
        "AND r.status = 'COMPLETED') AS failing FROM mission m JOIN vehicle v ON v.tenant_id = m.tenant_id "
        "AND v.vehicle_id = m.vehicle_id WHERE m.tenant_id = :tenant AND m.status = 'COMPLETED' "
        "AND EXISTS (SELECT 1 FROM mission_event e WHERE e.tenant_id = m.tenant_id "
        "AND e.mission_id = m.mission_id AND e.event_type = 'COMPLETED' AND e.occurred_at >= :start "
        "AND e.occurred_at <= :now)",
        "mission, mission_event, rotation, vehicle",
        rule="Mission terminée sur la période sans aucune rotation terminée.",
    ),
    # Statut de l'engin À L'INSTANT de la demande, lu dans l'historique des statuts (écrit par trigger
    # depuis la
    # création de l'engin). Une demande refusée n'est pas examinée : aucun carburant n'est sorti.
    Check(
        "FUEL_ISSUED_TO_OUT_OF_SERVICE_VEHICLE",
        "FUEL",
        "fuel.stock.read",
        True,
        "SELECT i.fuel_issue_id AS entity_id, v.fleet_number || ' · ' || "
        "to_char(i.requested_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') || ' UTC' AS reference, i.site_id, "
        "h.to_status IN ('OUT_OF_SERVICE', 'RETIRED') AS failing FROM fuel_issue i JOIN vehicle v "
        "ON v.tenant_id = i.tenant_id AND v.vehicle_id = i.vehicle_id JOIN LATERAL (SELECT s.to_status "
        "FROM vehicle_status_history s WHERE s.tenant_id = i.tenant_id AND s.vehicle_id = i.vehicle_id "
        "AND s.changed_at <= i.requested_at ORDER BY s.changed_at DESC, s.vehicle_status_history_id DESC "
        "LIMIT 1) h ON true WHERE i.tenant_id = :tenant AND i.requested_at >= :start "
        "AND i.requested_at <= :now AND NOT EXISTS (SELECT 1 FROM fuel_issue_decision d "
        "WHERE d.tenant_id = i.tenant_id AND d.fuel_issue_id = i.fuel_issue_id AND d.decision = 'REJECTED')",
        "fuel_issue, fuel_issue_decision, vehicle, vehicle_status_history",
        rule=(
            "Sortie de carburant non refusée, demandée sur la période alors que l'engin était hors service "
            "ou réformé (dernier statut connu à l'instant de la demande)."
        ),
    ),
    # Par engin et par site : au moins une position de traceur hors de toute affectation effective (active,
    # suspendue ou terminée), à la tolérance près. Les positions du téléphone ne sont pas examinées.
    Check(
        "GPS_WITHOUT_ASSIGNMENT",
        "GPS",
        "assignment.vehicle_assignment.read",
        True,
        "SELECT v.vehicle_id AS entity_id, v.fleet_number AS reference, p.site_id, "
        "bool_or(NOT coalesce(a.cover @> p.recorded_at, false)) AS failing FROM fleet_gps_position p "
        "JOIN vehicle v ON v.tenant_id = p.tenant_id AND v.vehicle_id = p.vehicle_id "
        "LEFT JOIN (SELECT va.vehicle_id, range_agg(tstzrange(va.valid_from - :tolerance_minutes "
        "* interval '1 minute', va.valid_to + :tolerance_minutes * interval '1 minute')) AS cover "
        "FROM vehicle_assignment va WHERE va.tenant_id = :tenant "
        "AND va.status IN ('ACTIVE', 'SUSPENDED', 'COMPLETED') GROUP BY va.vehicle_id) a "
        "ON a.vehicle_id = p.vehicle_id WHERE p.tenant_id = :tenant AND p.source = 'TRACKER' "
        "AND p.recorded_at >= :start AND p.recorded_at <= :now GROUP BY v.vehicle_id, v.fleet_number, "
        "p.site_id",
        "fleet_gps_position, vehicle, vehicle_assignment",
        rule=(
            "Engin dont au moins une position de traceur de la période tombe hors de toute affectation "
            "active, "
            "suspendue ou terminée, élargie de « tolerance_minutes » de part et d'autre."
        ),
    ),
    # Réconciliation avec le journal d'ingestion (0113) : par liaison de traceur et par site.
    Check(
        "GPS_TRACKER_REJECTIONS",
        "GPS",
        "fleet.gps.manage",
        True,
        "SELECT j.source_ref AS entity_id, coalesce(max(j.device_ref), j.source_ref::text) AS reference, "
        "j.site_id, count(*) FILTER (WHERE j.status IN ('REJECTED', 'QUARANTINED')) * 100 "
        "> :max_rejected_percent * count(*) AS failing FROM ingestion_journal j WHERE j.tenant_id = :tenant "
        "AND j.flow = 'GPS_TRACKER' AND j.site_id IS NOT NULL AND j.source_ref IS NOT NULL "
        "AND j.received_at >= :start AND j.received_at <= :now GROUP BY j.source_ref, j.site_id "
        "HAVING count(*) >= :min_messages",
        "ingestion_journal",
        rule=(
            "Liaison de traceur ayant au moins « min_messages » messages journalisés sur la période, dont "
            "plus "
            "de « max_rejected_percent » % refusés ou mis en quarantaine (doublons exclus du numérateur)."
        ),
    ),
)
BY_CODE: dict[str, Check] = {check.code: check for check in CHECKS}


def measure(
    db: Session,
    check: Check,
    *,
    tenant_id: UUID,
    sites: list[UUID] | None,
    start: datetime,
    now: datetime,
    examples: int = EXAMPLES,
    parameters: dict[str, Any] | None = None,
) -> Sequence[Row[Any]]:
    """Compteurs et exemples d'un contrôle ; `sites` à None : toute la société (portée déjà vérifiée).

    `parameters` : valeurs de `thresholds.bind_values` ; à défaut, les valeurs de travail.
    """
    bound = parameters if parameters is not None else {p.code: p.default for p in thresholds.PARAMETERS}
    params = {**bound, "tenant": tenant_id, "start": start, "now": now, "sites": sites, "examples": examples}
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
    effective = thresholds.current(auth.db, auth.tenant_id)
    values = thresholds.bind_values(effective)
    for check in CHECKS:
        scope = evaluate(auth.principal, check.permission)
        if scope is None or (site_id is not None and not scope.covers_site(site_id)):
            not_authorized.append(check.code)
            continue
        sites = [site_id] if site_id is not None else None if scope.tenant_wide else sorted(scope.site_ids)
        rows = measure(
            auth.db, check, tenant_id=auth.tenant_id, sites=sites, start=start, now=now, parameters=values
        )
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
                parameters=applied(thresholds.snapshot(effective, check.code)),
            )
        )
    return QualityReport(
        generated_at=now,
        period_start=start,
        period_days=period_days,
        checks=checks,
        not_authorized=not_authorized,
    )


def applied(snapshot: dict[str, Any] | None) -> list[QualityAppliedParameter]:
    """Paramètres figés (jsonb) rendus dans l'ordre de déclaration."""
    if not snapshot:
        return []
    order = [p.code for p in thresholds.PARAMETERS]
    return [
        QualityAppliedParameter(
            code=code, value=float(item["value"]), unit=item["unit"], origin=item["origin"]
        )
        for code, item in sorted(
            snapshot.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99
        )
    ]
