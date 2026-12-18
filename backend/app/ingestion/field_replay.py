"""Journal d'ingestion des saisies terrain rejouées (FINAL99 P11-09, migration 0119).

Une ligne de `ingestion_journal` (flux `FIELD_REPLAY`) par envoi d'une saisie terrain portant
`Idempotency-Key`, **après** authentification et autorisation de la route (dépendance `Require`) :

- `ACCEPTED` : écrite par `idempotency.complete`, donc dans la transaction de la ligne métier ; site et
  horodatage métier relus dans la ligne créée (valeurs stockées, éventuellement ramenées à l'heure serveur) ;
  `late` si cet horodatage est antérieur au repère (`watermark_at`, plus grand horodatage métier déjà accepté
  pour la même saisie et le même site). Aucun seuil : un tardif reste accepté, c'est un constat d'ordre.
- `DUPLICATE` : rejeu reconnu par la clé (`DUPLICATE_KEY`), ou pesée identique déjà enregistrée sous une autre
  clé (`DUPLICATE_CONTENT`, même transaction).
- `REJECTED` / `QUARANTINED` : refus métier (`AppError`), écrit dans une session détachée qui survit à
  l'annulation de la requête. `QUARANTINED` (`EVENT_TIME_FUTURE`) : le refus désigne l'horodatage métier et
  celui-ci est postérieur à la réception, donc horloge du terminal suspecte ; l'élément reste dans la file
  hors ligne du terminal, aucun corps n'est gardé côté serveur.

Données : ni corps, ni texte libre, ni identifiant de compte en clair. Clé de déduplication pseudonyme
(`k:` + SHA-256 de « compte:clé »), empreinte = celle de `idempotency_record`. Refus avant le routeur (contrat
JSON invalide, clé mal formée, permission absente) : non journalisés, comme pour les flux machine.
"""

import hashlib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.core.idempotency import IdempotencyClaim, claim, request_fingerprint
from app.core.tenancy import set_tenant_context
from app.ingestion.journal import IngestionTrace, Reason, Status

FieldEntry = Literal[
    "weighing_ticket", "hse_incident", "hse_inspection", "work_order", "fuel_issue", "vehicle_meter_reading"
]
CONTRACT_VERSION = 1
# Colonne de l'horodatage métier stocké, par saisie (clé primaire : `<table>_id`).
EVENT_COLUMN: dict[str, str] = {
    "weighing_ticket": "weighed_at",
    "hse_incident": "occurred_at",
    "hse_inspection": "performed_at",
    "work_order": "reported_at",
    "fuel_issue": "requested_at",
    "vehicle_meter_reading": "read_at",
}


def contract_of(entry: str) -> tuple[str, int]:
    return "field-" + entry.replace("_", "-"), CONTRACT_VERSION


def dedup_key(user_account_id: uuid.UUID, key: str) -> str:
    """Clé pseudonyme, identique à celle que recalcule `app.field_replay_keyed_rows` (0119)."""
    return "k:" + hashlib.sha256(f"{user_account_id}:{key}".encode()).hexdigest()


def _names_field(details: Any, name: str | None) -> bool:
    return (
        bool(name)
        and isinstance(details, list)
        and any(isinstance(d, dict) and d.get("field") == name for d in details)
    )


def classify(
    exc: AppError, *, event_at: datetime | None, event_field: str | None, received_at: datetime
) -> tuple[Status, Reason]:
    """Issue et motif normalisés d'un refus métier ; liste fermée (contrainte de 0119)."""
    if exc.code in ("IDEMPOTENCY_KEY_REUSED", "IDEMPOTENCY_IN_PROGRESS"):
        return "REJECTED", exc.code  # type: ignore[return-value]
    if (
        exc.code == "VALIDATION_ERROR"
        and event_at is not None
        and event_at.tzinfo is not None
        and event_at > received_at
        and _names_field(exc.details, event_field)
    ):
        return "QUARANTINED", "EVENT_TIME_FUTURE"
    if exc.code in ("REFERENCE_NOT_FOUND", "NOT_FOUND"):
        return "REJECTED", "REFERENCE_NOT_FOUND"
    if exc.status in (401, 403):
        return "REJECTED", "ACCESS_DENIED"
    if exc.status == 409:
        return "REJECTED", "BUSINESS_CONFLICT"
    if exc.code == "VALIDATION_ERROR":
        return "REJECTED", "VALIDATION_FAILED"
    return "REJECTED", "BUSINESS_RULE"


class FieldReplay:
    """Envoi d'une saisie terrain sous `Idempotency-Key` : réservation de la clé et trace dans le journal.

    Usage dans une route, à la place de `claim(...)` :

        replay = FieldReplay(auth, "hse_incident", key=..., path="/hse/incidents", payload=...,
                             site_id=body.site_id, event_at=body.occurred_at, event_field="occurred_at")
        with replay.guard():
            owned = replay.claim()
            ...  # rejeu ou création, inchangés
    """

    def __init__(
        self,
        auth: Authorized,
        entry: FieldEntry,
        *,
        key: str,
        path: str,
        payload: bytes,
        site_id: uuid.UUID | None,
        event_at: datetime | None,
        event_field: str | None,
    ) -> None:
        self.auth = auth
        self.entry = entry
        self.key = key
        self.path = path
        self.payload = payload
        self.event_at = event_at
        self.event_field = event_field
        self.received_at = auth.clock.now()
        self.trace = IngestionTrace(
            flow="FIELD_REPLAY",
            tenant_id=auth.tenant_id,
            received_at=self.received_at,
            payload_digest=request_fingerprint("POST", path, payload).hex(),
            site_id=site_id,
            source_recorded_at=event_at,
            dedup_key=dedup_key(auth.user_id, key),
            contract=contract_of(entry),
        )

    def claim(self) -> IdempotencyClaim:
        owned = claim(
            self.auth.db,
            tenant_id=self.auth.tenant_id,
            user_account_id=self.auth.user_id,
            key=self.key,
            method="POST",
            path=self.path,
            body=self.payload,
            now=self.received_at,
        )
        if owned.replay is not None:
            self.trace.outcome(
                "DUPLICATE",
                "DUPLICATE_KEY",
                target_table=self.entry if owned.replay.resource_type == self.entry else None,
                target_id=owned.replay.resource_id if owned.replay.resource_type == self.entry else None,
            )
            return owned
        return replace(owned, on_complete=self._complete)

    def _complete(self, db: Session, status: int, resource_type: str, resource_id: uuid.UUID) -> None:
        """Dans la transaction métier, après finalisation de la clé (voir `idempotency.complete`)."""
        if resource_type != self.entry:
            raise ValueError("type de ressource inattendu pour cette saisie terrain")
        row = db.execute(
            text(
                f"SELECT site_id, {EVENT_COLUMN[self.entry]} AS event_at FROM {self.entry}"  # noqa: S608
                f" WHERE tenant_id = :t AND {self.entry}_id = :id"
            ),
            {"t": self.auth.tenant_id, "id": resource_id},
        ).one()
        trace = self.trace
        trace.site_id, trace.source_recorded_at = row.site_id, row.event_at
        if status == 201:
            watermark = db.execute(
                text(
                    "SELECT max(source_recorded_at) FROM ingestion_journal WHERE tenant_id = :t"
                    " AND flow = 'FIELD_REPLAY' AND status = 'ACCEPTED' AND target_table = :e"
                    " AND site_id = :s"
                ),
                {"t": self.auth.tenant_id, "e": self.entry, "s": row.site_id},
            ).scalar_one_or_none()
            trace.watermark_at = watermark
            trace.late = watermark is not None and row.event_at < watermark
            trace.outcome("ACCEPTED", target_table=self.entry, target_id=resource_id)
        else:
            # Renvoi identique d'une pesée déjà enregistrée (RM-074) : la clé désigne le ticket existant.
            trace.outcome("DUPLICATE", "DUPLICATE_CONTENT", target_table=self.entry, target_id=resource_id)
        trace.write(db)

    def _contextualize(self, session: Session) -> None:
        set_tenant_context(session, self.auth.tenant_id)
        if self.trace.target_id is not None:
            # Rejeu reconnu : site de la ligne métier désignée par la clé.
            self.trace.site_id = session.execute(
                text("SELECT app.field_replay_target_site(:e, :id)"),
                {"e": self.trace.target_table, "id": self.trace.target_id},
            ).scalar_one()
        elif self.trace.site_id is not None:
            # Site lu dans le corps d'un envoi refusé : gardé seulement s'il appartient à la société (RLS).
            known = session.execute(
                text("SELECT 1 FROM site WHERE site_id = :s"), {"s": self.trace.site_id}
            ).scalar_one_or_none()
            if known is None:
                self.trace.site_id = None

    @contextmanager
    def guard(self) -> Iterator[None]:
        try:
            yield
        except AppError as exc:
            # La transaction de la requête est annulée : une acceptation écrite avec elle disparaît aussi.
            status, reason = classify(
                exc, event_at=self.event_at, event_field=self.event_field, received_at=self.received_at
            )
            trace = self.trace
            trace.written = False
            trace.watermark_at = trace.late = None
            trace.outcome(status, reason)
            trace.write_detached(self._contextualize)
            raise
        else:
            if self.trace.status == "DUPLICATE" and not self.trace.written:
                self.trace.write_detached(self._contextualize)


# --- Rattrapage contrôlé du journal (commande `minefleet ingestion-field-backfill`) ------------------------

_BACKFILL = text(
    "INSERT INTO ingestion_journal (tenant_id, site_id, flow, channel, contract_id, contract_version,"
    " received_at, status, dedup_key, payload_digest, target_table, target_id)"
    " SELECT app.current_tenant_id(), k.site_id, 'FIELD_REPLAY', 'BACKFILL',"
    " 'field-' || replace(k.target_table, '_', '-'), 1, k.received_at, 'ACCEPTED',"
    " k.dedup_key, k.payload_digest, k.target_table, k.target_id"
    " FROM app.field_replay_keyed_rows(CAST(:start AS date)::timestamp AT TIME ZONE 'UTC',"
    " (CAST(:end AS date) + 1)::timestamp AT TIME ZONE 'UTC') k WHERE k.site_id IS NOT NULL"
    " ON CONFLICT (tenant_id, target_table, target_id) WHERE flow = 'FIELD_REPLAY' AND status = 'ACCEPTED'"
    " DO NOTHING"
)
_COUNT = text(
    "SELECT count(*) FILTER (WHERE k.site_id IS NOT NULL AND NOT EXISTS ("
    "  SELECT 1 FROM ingestion_journal j WHERE j.tenant_id = app.current_tenant_id()"
    "  AND j.flow = 'FIELD_REPLAY' AND j.status = 'ACCEPTED' AND j.target_table = k.target_table"
    "  AND j.target_id = k.target_id)) AS missing,"
    " count(*) FILTER (WHERE k.site_id IS NULL) AS target_missing"
    " FROM app.field_replay_keyed_rows(CAST(:start AS date)::timestamp AT TIME ZONE 'UTC',"
    " (CAST(:end AS date) + 1)::timestamp AT TIME ZONE 'UTC') k"
)


@dataclass(frozen=True)
class BackfillResult:
    apply: bool
    missing: int
    inserted: int
    target_missing: int

    def as_json(self) -> dict[str, object]:
        return {
            "mode": "apply" if self.apply else "dry-run",
            "journal_missing": self.missing,
            "inserted": self.inserted,
            "keyed_rows_without_target": self.target_missing,
        }


def backfill(db: Session, *, start: date, end: date, apply: bool) -> BackfillResult:
    """Reconstruit les acceptations manquantes depuis `idempotency_record`, contexte société déjà posé.

    Lecture seule sans `apply` (l'appelant annule la transaction). Avec `apply` : insertion en canal
    `BACKFILL`, idempotente (une seule acceptation par ligne métier, index unique de 0119) ; rien n'est
    recréé côté métier, aucun horodatage métier ni repère n'est inventé (`source_recorded_at` et `late`
    restent NULL).
    """
    if end < start or (end - start).days >= 31:
        raise ValueError("période invalide (31 jours au plus)")
    params = {"start": start, "end": end}
    counts = db.execute(_COUNT, params).one()
    inserted = int(db.execute(_BACKFILL, params).rowcount or 0) if apply else 0  # type: ignore[attr-defined]
    return BackfillResult(apply, int(counts.missing), inserted, int(counts.target_missing))
