"""Lecture des data marts (migrations 0116 et 0121, DATA_ENGINEERING_ARCHITECTURE.md §10).

Les vues `mart_*` (security_invoker, dont `mart_rotation` de 0121) et la fonction
`app.mart_vehicle_availability_day` s'exécutent sous la RLS du rôle appelant : seule la société du contexte
posé sur la session est lue, rien sans contexte. Les droits par site ne relèvent pas de la base : un lecteur
applicatif doit filtrer `site_id` selon le périmètre de l'utilisateur (`site_ids`), comme le font les écrans
d'indicateurs.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session

Mart = Literal["production", "fuel", "maintenance", "availability", "rotations"]
MAX_DAYS = 366

# Requêtes figées (aucun identifiant composé à partir d'une saisie).
_QUERIES: dict[str, str] = {
    "production": (
        "SELECT * FROM mart_site_production_day WHERE day BETWEEN :start AND :end"
        " ORDER BY day, site_id, material_id"
    ),
    "fuel": (
        "SELECT * FROM mart_vehicle_fuel_day WHERE day BETWEEN :start AND :end"
        " ORDER BY day, site_id, vehicle_id"
    ),
    "maintenance": (
        "SELECT * FROM mart_vehicle_maintenance_day WHERE day BETWEEN :start AND :end"
        " ORDER BY day, site_id, vehicle_id"
    ),
    "availability": "SELECT * FROM app.mart_vehicle_availability_day(:start, :end)",
    # Migration 0121 (P12-12) : une ligne par rotation terminée.
    "rotations": (
        "SELECT * FROM mart_rotation WHERE day BETWEEN :start AND :end"
        " ORDER BY day, site_id, unloaded_at, rotation_id"
    ),
}
MARTS: tuple[str, ...] = tuple(_QUERIES)


@dataclass(frozen=True)
class MartRow:
    mart: str
    values: dict[str, object]

    def as_json(self) -> dict[str, object]:
        out: dict[str, object] = {"mart": self.mart}
        for key, value in self.values.items():
            if isinstance(value, datetime):  # instant (fait rotations) : ISO 8601 avec décalage
                out[key] = value.isoformat()
            elif isinstance(value, uuid.UUID | date):
                out[key] = str(value)
            elif isinstance(value, Decimal):
                out[key] = str(value)
            else:
                out[key] = value
        return out


def _unknown_cost(mart: str, row: dict[str, Any]) -> dict[str, Any]:
    """Coût pièces d'un jour dont AUCUNE sortie n'est valorisée : inconnu (None), pas zéro.

    La vue 0116 rend 0 dans ce cas (somme vide) ; un jour sans sortie de pièces garde son vrai 0.
    """
    if mart == "maintenance" and row["parts_issues_unvalued"] and not row["parts_issues_valued"]:
        row["parts_cost_known"] = None
    return row


def read_mart(
    db: Session,
    mart: str,
    *,
    start: date,
    end: date,
    site_ids: Iterable[uuid.UUID] | None = None,
) -> list[MartRow]:
    """Lignes d'un fait sur [start, end] (jours locaux), sous le contexte société déjà posé sur `db`.

    `site_ids` : périmètre de sites de l'appelant (None = toute la société).
    """
    if mart not in _QUERIES:
        raise ValueError(f"fait inconnu : {mart}")
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValueError(f"période invalide ({MAX_DAYS} jours au plus)")
    sites = None if site_ids is None else set(site_ids)
    rows = db.execute(text(_QUERIES[mart]), {"start": start, "end": end}).mappings().all()
    return [
        MartRow(mart, _unknown_cost(mart, dict(row)))
        for row in rows
        if sites is None or row["site_id"] in sites
    ]


# --- Lecture paginée et filtrée (API analytique P11-11) ----------------------------------------------------
# Même source que `read_mart` (vue ou fonction, aucun recalcul), complétée des seuls libellés des dimensions
# (code de site, numéro de parc, code de matière) et filtrée DANS la requête : périmètre de sites de
# l'appelant (`:sites`, NULL = société entière), engin ou matière, pagination. Requêtes entièrement figées.

_PAGED: dict[str, str] = {
    "production": (
        "WITH f AS (SELECT * FROM mart_site_production_day WHERE day BETWEEN :start AND :end)"
        " SELECT f.*, ds.code AS site_code, dm.code AS material_code, count(*) OVER () AS total_rows"
        " FROM f JOIN mart_dim_site ds ON ds.site_id = f.site_id"
        " LEFT JOIN mart_dim_material dm ON dm.material_id = f.material_id"
        " WHERE (CAST(:sites AS uuid[]) IS NULL OR f.site_id = ANY(CAST(:sites AS uuid[])))"
        " AND (CAST(:material AS uuid) IS NULL OR f.material_id = CAST(:material AS uuid))"
        " ORDER BY f.day, f.site_id, f.material_id LIMIT :limit OFFSET :offset"
    ),
    "fuel": (
        "WITH f AS (SELECT * FROM mart_vehicle_fuel_day WHERE day BETWEEN :start AND :end)"
        " SELECT f.*, ds.code AS site_code, dv.fleet_number, count(*) OVER () AS total_rows"
        " FROM f JOIN mart_dim_site ds ON ds.site_id = f.site_id"
        " LEFT JOIN mart_dim_vehicle dv ON dv.vehicle_id = f.vehicle_id"
        " WHERE (CAST(:sites AS uuid[]) IS NULL OR f.site_id = ANY(CAST(:sites AS uuid[])))"
        " AND (CAST(:vehicle AS uuid) IS NULL OR f.vehicle_id = CAST(:vehicle AS uuid))"
        " ORDER BY f.day, f.site_id, f.vehicle_id LIMIT :limit OFFSET :offset"
    ),
    "maintenance": (
        "WITH f AS (SELECT * FROM mart_vehicle_maintenance_day WHERE day BETWEEN :start AND :end)"
        " SELECT f.*, ds.code AS site_code, dv.fleet_number, count(*) OVER () AS total_rows"
        " FROM f JOIN mart_dim_site ds ON ds.site_id = f.site_id"
        " LEFT JOIN mart_dim_vehicle dv ON dv.vehicle_id = f.vehicle_id"
        " WHERE (CAST(:sites AS uuid[]) IS NULL OR f.site_id = ANY(CAST(:sites AS uuid[])))"
        " AND (CAST(:vehicle AS uuid) IS NULL OR f.vehicle_id = CAST(:vehicle AS uuid))"
        " ORDER BY f.day, f.site_id, f.vehicle_id LIMIT :limit OFFSET :offset"
    ),
    "availability": (
        # Forme à trois paramètres (0123) : l'engin est filtré DANS la fonction (NULL = toute la flotte).
        "WITH f AS (SELECT * FROM app.mart_vehicle_availability_day(:start, :end, CAST(:vehicle AS uuid)))"
        " SELECT f.*, ds.code AS site_code, dv.fleet_number, count(*) OVER () AS total_rows"
        " FROM f JOIN mart_dim_site ds ON ds.site_id = f.site_id"
        " LEFT JOIN mart_dim_vehicle dv ON dv.vehicle_id = f.vehicle_id"
        " WHERE (CAST(:sites AS uuid[]) IS NULL OR f.site_id = ANY(CAST(:sites AS uuid[])))"
        " AND (CAST(:vehicle AS uuid) IS NULL OR f.vehicle_id = CAST(:vehicle AS uuid))"
        " ORDER BY f.day, f.site_id, f.vehicle_id LIMIT :limit OFFSET :offset"
    ),
    # Grain rotation : libellés du site, de l'engin, de la matière et des deux lieux du trajet (codes, RLS).
    "rotations": (
        "WITH f AS (SELECT * FROM mart_rotation WHERE day BETWEEN :start AND :end)"
        " SELECT f.*, ds.code AS site_code, dv.fleet_number, dm.code AS material_code,"
        " lo.code AS origin_code, ld.code AS destination_code, count(*) OVER () AS total_rows"
        " FROM f JOIN mart_dim_site ds ON ds.site_id = f.site_id"
        " LEFT JOIN mart_dim_vehicle dv ON dv.vehicle_id = f.vehicle_id"
        " LEFT JOIN mart_dim_material dm ON dm.material_id = f.material_id"
        " LEFT JOIN site_location lo"
        " ON lo.tenant_id = f.tenant_id AND lo.site_location_id = f.origin_location_id"
        " LEFT JOIN site_location ld"
        " ON ld.tenant_id = f.tenant_id AND ld.site_location_id = f.destination_location_id"
        " WHERE (CAST(:sites AS uuid[]) IS NULL OR f.site_id = ANY(CAST(:sites AS uuid[])))"
        " AND (CAST(:vehicle AS uuid) IS NULL OR f.vehicle_id = CAST(:vehicle AS uuid))"
        " AND (CAST(:material AS uuid) IS NULL OR f.material_id = CAST(:material AS uuid))"
        " ORDER BY f.day, f.site_id, f.unloaded_at, f.rotation_id LIMIT :limit OFFSET :offset"
    ),
}

# Dernier enregistrement source qui alimente le fait, dans le périmètre de sites (toutes dates confondues) :
# fraîcheur des DONNÉES ; le calcul, lui, est refait à chaque lecture (aucune copie).
_LAST_SOURCE: dict[str, str] = {
    "production": (
        "SELECT greatest("
        " (SELECT max(r.unloaded_at) FROM rotation r"
        " JOIN mission m ON m.tenant_id = r.tenant_id AND m.mission_id = r.mission_id"
        " WHERE r.status = 'COMPLETED'"
        " AND (CAST(:sites AS uuid[]) IS NULL OR m.site_id = ANY(CAST(:sites AS uuid[])))),"
        " (SELECT max(greatest(t.recorded_at, d.decided_at)) FROM weighing_ticket t"
        " JOIN rotation r ON r.tenant_id = t.tenant_id AND r.rotation_id = t.rotation_id"
        " JOIN mission m ON m.tenant_id = r.tenant_id AND m.mission_id = r.mission_id"
        " LEFT JOIN weighing_ticket_decision d"
        " ON d.tenant_id = t.tenant_id AND d.weighing_ticket_id = t.weighing_ticket_id"
        " WHERE CAST(:sites AS uuid[]) IS NULL OR m.site_id = ANY(CAST(:sites AS uuid[]))))"
    ),
    "fuel": (
        "SELECT max(greatest(i.recorded_at, d.decided_at)) FROM fuel_issue i"
        " LEFT JOIN fuel_issue_decision d ON d.tenant_id = i.tenant_id AND d.fuel_issue_id = i.fuel_issue_id"
        " WHERE CAST(:sites AS uuid[]) IS NULL OR i.site_id = ANY(CAST(:sites AS uuid[]))"
    ),
    "maintenance": (
        "WITH wo AS (SELECT wo.tenant_id, wo.work_order_id, wo.closed_at FROM work_order wo"
        " JOIN vehicle v ON v.tenant_id = wo.tenant_id AND v.vehicle_id = wo.vehicle_id"
        " WHERE CAST(:sites AS uuid[]) IS NULL OR v.site_id = ANY(CAST(:sites AS uuid[])))"
        " SELECT greatest("
        " (SELECT max(closed_at) FROM wo),"
        " (SELECT max(l.recorded_at) FROM work_order_labour l"
        " JOIN wo ON wo.tenant_id = l.tenant_id AND wo.work_order_id = l.work_order_id),"
        " (SELECT max(p.recorded_at) FROM spare_part_movement p"
        " JOIN wo ON wo.tenant_id = p.tenant_id AND wo.work_order_id = p.work_order_id"
        " WHERE p.movement_type = 'ISSUE'))"
    ),
    "availability": (
        "SELECT max(greatest(wo.reported_at, wo.started_at, wo.closed_at)) FROM work_order wo"
        " JOIN vehicle v ON v.tenant_id = wo.tenant_id AND v.vehicle_id = wo.vehicle_id"
        " WHERE CAST(:sites AS uuid[]) IS NULL OR v.site_id = ANY(CAST(:sites AS uuid[]))"
    ),
    "rotations": (
        "SELECT max(r.unloaded_at) FROM rotation r"
        " JOIN mission m ON m.tenant_id = r.tenant_id AND m.mission_id = r.mission_id"
        " WHERE r.status = 'COMPLETED'"
        " AND (CAST(:sites AS uuid[]) IS NULL OR m.site_id = ANY(CAST(:sites AS uuid[])))"
    ),
}

_UUIDS = ARRAY(PG_UUID(as_uuid=True))


@dataclass(frozen=True)
class MartPage:
    rows: list[dict[str, object]]
    total: int


def read_mart_page(
    db: Session,
    mart: str,
    *,
    start: date,
    end: date,
    site_ids: Iterable[uuid.UUID] | None,
    vehicle_id: uuid.UUID | None = None,
    material_id: uuid.UUID | None = None,
    limit: int,
    offset: int,
) -> MartPage:
    """Page d'un fait sur [start, end] (jours locaux), contexte société déjà posé ; `site_ids` None = société.

    Lignes de la vue telles quelles (sans `tenant_id`), plus `site_code` et `fleet_number` ou
    `material_code` ; seule exception : le coût pièces inconnu (`_unknown_cost`).
    """
    if mart not in _PAGED:
        raise ValueError(f"fait inconnu : {mart}")
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValueError(f"période invalide ({MAX_DAYS} jours au plus)")
    params = {
        "start": start,
        "end": end,
        "sites": None if site_ids is None else sorted(site_ids),
        "vehicle": vehicle_id,
        "material": material_id,
        "limit": limit,
        "offset": offset,
    }
    query = text(_PAGED[mart]).bindparams(bindparam("sites", type_=_UUIDS))
    rows = [_unknown_cost(mart, dict(row)) for row in db.execute(query, params).mappings().all()]
    if rows:
        total = int(rows[0]["total_rows"])
    elif offset == 0:
        total = 0
    else:  # page au-delà de la dernière : total relu sur la première ligne
        first = db.execute(query, {**params, "limit": 1, "offset": 0}).mappings().first()
        total = 0 if first is None else int(first["total_rows"])
    for row in rows:
        del row["total_rows"], row["tenant_id"]
    return MartPage(rows, total)


def last_source_at(db: Session, mart: str, *, site_ids: Iterable[uuid.UUID] | None) -> datetime | None:
    """Horodatage du dernier enregistrement source du fait dans le périmètre (None : aucune donnée)."""
    query = text(_LAST_SOURCE[mart]).bindparams(bindparam("sites", type_=_UUIDS))
    value: datetime | None = db.execute(
        query, {"sites": None if site_ids is None else sorted(site_ids)}
    ).scalar_one()
    return value
