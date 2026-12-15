"""Temps de rotation par trajet (P06-A) : durée habituelle, dispersion et rotations inhabituelles.

Statistique descriptive, sans prédiction. Une rotation inhabituelle est un fait à examiner : aucune cause
n'est avancée, aucun conducteur n'est nommé et rien n'est déclenché.
"""

import uuid
from datetime import datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from app.authz.dependencies import Authorized
from app.core.config import get_settings
from app.core.errors import AppError

# En dessous, une durée « habituelle » n'aurait pas de sens : rien n'est calculé.
MINIMUM_ROTATIONS = 10
# Règle de Tukey (3e quartile + 1,5 fois l'écart interquartile), et au moins 1,5 fois la médiane : sur un
# trajet très régulier, quelques minutes de plus ne sont pas un fait à examiner.
IQR_FACTOR = 1.5
MEDIAN_FACTOR = 1.5
UNUSUAL_SHOWN = 20
# Plancher absolu, quel que soit MF_ROTATION_MIN_CYCLE : une rotation de durée nulle n'est jamais plausible
# (chargement et déchargement au même instant) et une médiane nulle rendrait le ratio « fois la médiane »
# sans objet. Elle est écartée et annoncée comme trop courte.
SHORTEST_PLAUSIBLE_SECONDS = 1.0


class CycleRoute(BaseModel):
    site_id: uuid.UUID
    origin_location_id: uuid.UUID
    destination_location_id: uuid.UUID
    origin_name: str
    destination_name: str
    rotations: int
    # Absents sous MINIMUM_ROTATIONS.
    median_seconds: int | None
    # La moitié centrale des rotations dure entre ces deux valeurs.
    lower_quartile_seconds: int | None
    upper_quartile_seconds: int | None
    unusual_rotations: int | None


class UnusualRotation(BaseModel):
    mission_id: uuid.UUID
    sequence: int
    site_id: uuid.UUID
    origin_name: str
    destination_name: str
    unloaded_at: datetime
    duration_seconds: int
    median_seconds: int
    # Étapes de la rotation ; absentes si l'étape n'a pas été saisie.
    loading_seconds: int | None
    haul_seconds: int | None
    unloading_seconds: int | None


class CycleStatistics(BaseModel):
    period_start: datetime
    period_end: datetime
    minimum_rotations: int
    routes: list[CycleRoute]
    unusual: list[UnusualRotation]
    # Nombre complet ; `unusual` est limité aux plus éloignées de la médiane.
    unusual_total: int
    # Rotations trop courtes pour être plausibles, écartées du calcul (RM rotation_min_cycle).
    excluded_short: int


# MATERIALIZED partout : sans lui, PostgreSQL peut recalculer les quartiles pour chaque rotation.
_CYCLES = (
    "WITH cycle AS MATERIALIZED (SELECT m.site_id, m.origin_location_id AS origin, "
    "m.destination_location_id AS destination, r.mission_id, r.sequence, r.loading_started_at, r.loaded_at, "
    "r.unloading_started_at, r.unloaded_at, "
    "EXTRACT(epoch FROM r.unloaded_at - r.loading_started_at)::float8 AS seconds "
    "FROM rotation r JOIN mission m ON m.tenant_id = r.tenant_id AND m.mission_id = r.mission_id "
    "WHERE r.tenant_id = :tenant AND r.status = 'COMPLETED' "
    "AND r.unloaded_at >= :start AND r.unloaded_at < :end "
    "AND (:sites IS NULL OR m.site_id = ANY(:sites))), "
    "quartile AS MATERIALIZED (SELECT site_id, origin, destination, count(*) AS n, "
    "percentile_cont(0.25) WITHIN GROUP (ORDER BY seconds) AS q1, "
    "percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) AS q2, "
    "percentile_cont(0.75) WITHIN GROUP (ORDER BY seconds) AS q3 "
    "FROM cycle WHERE seconds >= :shortest GROUP BY site_id, origin, destination), "
    "unusual AS MATERIALIZED (SELECT c.*, q.q2 "
    "FROM cycle c JOIN quartile q USING (site_id, origin, destination) "
    "WHERE q.n >= :minimum AND c.seconds > q.q3 + :iqr * (q.q3 - q.q1) AND c.seconds > :ratio * q.q2) "
)
_ROUTES = text(
    _CYCLES + "SELECT q.site_id, q.origin, q.destination, "  # noqa: S608 - texte constant, valeurs en paramètres
    "o.name AS origin_name, d.name AS destination_name, q.n, q.q1, q.q2, q.q3, "
    "(SELECT count(*) FROM unusual u WHERE (u.site_id, u.origin, u.destination) "
    "  = (q.site_id, q.origin, q.destination)) AS unusual, "
    "(SELECT count(*) FROM cycle WHERE seconds < :shortest) AS excluded "
    "FROM quartile q JOIN site_location o ON o.tenant_id = :tenant AND o.site_location_id = q.origin "
    "JOIN site_location d ON d.tenant_id = :tenant AND d.site_location_id = q.destination "
    "UNION ALL SELECT NULL, NULL, NULL, NULL, NULL, 0, NULL, NULL, NULL, 0, "
    "(SELECT count(*) FROM cycle WHERE seconds < :shortest) "
    "ORDER BY n DESC, origin_name, destination_name, site_id"
).bindparams(bindparam("sites", type_=ARRAY(PG_UUID(as_uuid=True))))
_UNUSUAL = text(
    _CYCLES + "SELECT u.*, o.name AS origin_name, d.name AS destination_name "
    "FROM unusual u JOIN site_location o ON o.tenant_id = :tenant AND o.site_location_id = u.origin "
    "JOIN site_location d ON d.tenant_id = :tenant AND d.site_location_id = u.destination "
    "ORDER BY u.seconds / NULLIF(u.q2, 0) DESC NULLS LAST, u.mission_id, u.sequence LIMIT :shown"
).bindparams(bindparam("sites", type_=ARRAY(PG_UUID(as_uuid=True))))


def _between(start: datetime | None, end: datetime | None) -> int | None:
    return round((end - start).total_seconds()) if start is not None and end is not None else None


def cycle_statistics(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    period_start: datetime | None,
    period_end: datetime | None,
) -> CycleStatistics:
    settings = get_settings()
    end = period_end or auth.clock.now()
    start = period_start or end - timedelta(days=7)
    if start >= end or end - start > settings.indicators_max_period:
        raise AppError("VALIDATION_ERROR", details=[{"field": "period_start", "type": "invalid_period"}])
    # Même règle que les indicateurs voisins : un site hors portée donne un résultat vide, sans le dire.
    sites = None if auth.scope.tenant_wide else set(auth.scope.site_ids)
    if site_id is not None:
        sites = {site_id} if sites is None or site_id in sites else set()
    params = {
        "tenant": auth.tenant_id,
        "start": start,
        "end": end,
        "sites": None if sites is None else sorted(sites),
        "shortest": max(settings.rotation_min_cycle.total_seconds(), SHORTEST_PLAUSIBLE_SECONDS),
        "minimum": MINIMUM_ROTATIONS,
        "iqr": IQR_FACTOR,
        "ratio": MEDIAN_FACTOR,
    }
    rows = auth.db.execute(_ROUTES, params).all()
    unusual = auth.db.execute(_UNUSUAL, {**params, "shown": UNUSUAL_SHOWN}).all()
    routes = []
    for row in rows:
        if row.site_id is None:  # ligne technique : porte le nombre de rotations écartées
            continue
        enough = row.n >= MINIMUM_ROTATIONS
        routes.append(
            CycleRoute(
                site_id=row.site_id,
                origin_location_id=row.origin,
                destination_location_id=row.destination,
                origin_name=row.origin_name,
                destination_name=row.destination_name,
                rotations=row.n,
                median_seconds=round(row.q2) if enough else None,
                lower_quartile_seconds=round(row.q1) if enough else None,
                upper_quartile_seconds=round(row.q3) if enough else None,
                unusual_rotations=row.unusual if enough else None,
            )
        )
    return CycleStatistics(
        period_start=start,
        period_end=end,
        minimum_rotations=MINIMUM_ROTATIONS,
        routes=routes,
        unusual=[
            UnusualRotation(
                mission_id=row.mission_id,
                sequence=row.sequence,
                site_id=row.site_id,
                origin_name=row.origin_name,
                destination_name=row.destination_name,
                unloaded_at=row.unloaded_at,
                duration_seconds=round(row.seconds),
                median_seconds=round(row.q2),
                loading_seconds=_between(row.loading_started_at, row.loaded_at),
                haul_seconds=_between(row.loaded_at, row.unloading_started_at),
                unloading_seconds=_between(row.unloading_started_at, row.unloaded_at),
            )
            for row in unusual
        ],
        unusual_total=sum(row.unusual for row in rows),
        excluded_short=rows[0].excluded,
    )
