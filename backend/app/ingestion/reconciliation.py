"""Réconciliation lecture seule du journal d'ingestion (0113) avec les tables cibles, par société.

`app.ingestion_reconciliation(from, to)` s'exécute sous la RLS de l'appelant : seule la société du
contexte est lue. Aucune écriture, aucun rejeu : le rejeu contrôlé est une procédure manuelle
(docs/architecture/DATA_ENGINEERING_ARCHITECTURE.md, « Rejeu contrôlé »).
"""

import uuid
from dataclasses import asdict, dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

MAX_DAYS = 31


@dataclass(frozen=True)
class ReconciliationRow:
    day: date
    flow: str
    site_id: uuid.UUID | None
    accepted: int
    duplicate: int
    rejected: int
    quarantined: int
    target_rows: int
    accepted_missing_in_target: int
    target_rows_without_journal: int

    def as_json(self) -> dict[str, object]:
        data = asdict(self)
        data["day"] = self.day.isoformat()
        data["site_id"] = str(self.site_id) if self.site_id else None
        return data


def reconcile(db: Session, *, start: date, end: date) -> list[ReconciliationRow]:
    """Comptes par jour UTC, flux et site, sous le contexte société déjà posé sur `db`."""
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValueError(f"période invalide ({MAX_DAYS} jours au plus)")
    rows = db.execute(
        text("SELECT * FROM app.ingestion_reconciliation(:start, :end)"), {"start": start, "end": end}
    ).all()
    return [ReconciliationRow(**row._asdict()) for row in rows]


@dataclass(frozen=True)
class NormalizationRow:
    """Comptes source ↔ normalisé (migration 0115) par jour UTC de l'instant métier, flux et site."""

    day: date
    flow: str
    site_id: uuid.UUID | None
    source_rows: int
    normalized_rows: int
    pending_rows: int
    missing_rows: int
    stale_rows: int
    kept_rows: int

    def as_json(self) -> dict[str, object]:
        data = asdict(self)
        data["day"] = self.day.isoformat()
        data["site_id"] = str(self.site_id) if self.site_id else None
        return data


def reconcile_normalization(db: Session, *, start: date, end: date) -> list[NormalizationRow]:
    """`app.normalization_reconciliation`, sous le contexte société déjà posé sur `db` ; lecture seule."""
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValueError(f"période invalide ({MAX_DAYS} jours au plus)")
    rows = db.execute(
        text("SELECT * FROM app.normalization_reconciliation(:start, :end)"), {"start": start, "end": end}
    ).all()
    return [NormalizationRow(**row._asdict()) for row in rows]
