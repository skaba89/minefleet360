"""Réconciliation lecture seule du journal d'ingestion (0113) avec les tables cibles, par société.

`app.ingestion_reconciliation(from, to)` s'exécute sous la RLS de l'appelant : seule la société du
contexte est lue. Aucune écriture, aucun rejeu : le rejeu contrôlé est une procédure manuelle
(docs/architecture/DATA_ENGINEERING_ARCHITECTURE.md, « Rejeu contrôlé »).
"""

import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime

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


@dataclass(frozen=True)
class FieldGapRow:
    """Écart d'une saisie terrain rejouée (0119), ligne par ligne."""

    day: date
    gap: str
    target_table: str
    # NULL pour une note d'atelier dont l'événement ne peut être désigné depuis la clé (0120).
    target_id: uuid.UUID | None
    site_id: uuid.UUID | None

    def as_json(self) -> dict[str, object]:
        return {
            "kind": "gap",
            "day": self.day.isoformat(),
            "gap": self.gap,
            "target_table": self.target_table,
            "target_id": str(self.target_id) if self.target_id else None,
            "site_id": str(self.site_id) if self.site_id else None,
        }


@dataclass(frozen=True)
class FieldLatenessRow:
    """Acceptations et tardifs d'une saisie terrain par jour UTC de réception et site, repère courant."""

    day: date
    target_table: str
    site_id: uuid.UUID | None
    accepted: int
    late: int
    watermark_at: datetime | None

    def as_json(self) -> dict[str, object]:
        return {
            "kind": "lateness",
            "day": self.day.isoformat(),
            "target_table": self.target_table,
            "site_id": str(self.site_id) if self.site_id else None,
            "accepted": self.accepted,
            "late": self.late,
            "watermark_at": self.watermark_at.isoformat() if self.watermark_at else None,
        }


def field_gaps(db: Session, *, start: date, end: date) -> list[FieldGapRow]:
    """`app.field_replay_gaps`, sous le contexte société déjà posé sur `db` ; lecture seule."""
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValueError(f"période invalide ({MAX_DAYS} jours au plus)")
    rows = db.execute(
        text("SELECT * FROM app.field_replay_gaps(:start, :end)"), {"start": start, "end": end}
    ).all()
    return [FieldGapRow(**row._asdict()) for row in rows]


def field_lateness(db: Session, *, start: date, end: date) -> list[FieldLatenessRow]:
    """Tardifs par saisie et site ; `watermark_at` = repère courant (toutes dates), sous la RLS de `db`."""
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValueError(f"période invalide ({MAX_DAYS} jours au plus)")
    rows = db.execute(
        text(
            "SELECT (j.received_at AT TIME ZONE 'UTC')::date AS day, j.target_table, j.site_id,"
            " count(*) AS accepted, count(*) FILTER (WHERE j.late) AS late,"
            " (SELECT max(w.source_recorded_at) FROM ingestion_journal w WHERE w.tenant_id = j.tenant_id"
            "  AND w.flow = 'FIELD_REPLAY' AND w.status = 'ACCEPTED' AND w.target_table = j.target_table"
            "  AND w.site_id IS NOT DISTINCT FROM j.site_id) AS watermark_at"
            " FROM ingestion_journal j WHERE j.tenant_id = app.current_tenant_id()"
            " AND j.flow = 'FIELD_REPLAY' AND j.status = 'ACCEPTED'"
            " AND j.received_at >= CAST(:start AS date)::timestamp AT TIME ZONE 'UTC'"
            " AND j.received_at < (CAST(:end AS date) + 1)::timestamp AT TIME ZONE 'UTC'"
            " GROUP BY j.tenant_id, 1, 2, 3 ORDER BY 1, 2, 3"
        ),
        {"start": start, "end": end},
    ).all()
    return [FieldLatenessRow(**row._asdict()) for row in rows]
