"""Lecture des data marts (migration 0116, DATA_ENGINEERING_ARCHITECTURE.md §10).

Les vues `mart_*` (security_invoker) et la fonction `app.mart_vehicle_availability_day` s'exécutent sous la
RLS du rôle appelant : seule la société du contexte posé sur la session est lue, rien sans contexte. Les
droits par site ne relèvent pas de la base : un lecteur applicatif doit filtrer `site_id` selon le périmètre
de l'utilisateur (`site_ids`), comme le font les écrans d'indicateurs.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

Mart = Literal["production", "fuel", "maintenance", "availability"]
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
}
MARTS: tuple[str, ...] = tuple(_QUERIES)


@dataclass(frozen=True)
class MartRow:
    mart: str
    values: dict[str, object]

    def as_json(self) -> dict[str, object]:
        out: dict[str, object] = {"mart": self.mart}
        for key, value in self.values.items():
            if isinstance(value, uuid.UUID | date):
                out[key] = str(value)
            elif isinstance(value, Decimal):
                out[key] = str(value)
            else:
                out[key] = value
        return out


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
    return [MartRow(mart, dict(row)) for row in rows if sites is None or row["site_id"] in sites]
