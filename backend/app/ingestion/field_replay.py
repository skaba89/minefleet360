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

Extension P12-11 (migration 0120), même sémantique :
- note d'avancement d'atelier sous `Idempotency-Key` (`work_order_note`) : ligne cible = événement `NOTED` de
  `work_order_event` inséré par la transaction (repéré par `xmin`, sans heuristique) ; horodatage métier =
  heure serveur de cet événement (le corps n'en porte aucun : jamais de quarantaine) ;
- événement ou étape de mission sous `client_event_id` (`MissionEventReplay`) : ligne cible = `mission_event`,
  clé pseudonyme `e:` + SHA-256 de l'identifiant client, empreinte = SHA-256 de « mission:type:identifiant ».
"""

import hashlib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.authz.dependencies import Authorized
from app.core.errors import AppError, map_integrity_error
from app.core.idempotency import IdempotencyClaim, claim, request_fingerprint
from app.core.tenancy import set_tenant_context
from app.ingestion.journal import IngestionTrace, Reason, Status, TargetTable

FieldEntry = Literal[
    "weighing_ticket",
    "hse_incident",
    "hse_inspection",
    "work_order",
    "fuel_issue",
    "vehicle_meter_reading",
    "work_order_note",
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


# Table de la ligne cible quand elle diffère du nom de la saisie (0120).
TARGET_TABLE: dict[str, str] = {"work_order_note": "work_order_event"}


def contract_of(entry: str) -> tuple[str, int]:
    return "field-" + entry.replace("_", "-"), CONTRACT_VERSION


def target_of(entry: str) -> str:
    return TARGET_TABLE.get(entry, entry)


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


def accept(
    db: Session,
    trace: IngestionTrace,
    target_table: TargetTable,
    target_id: uuid.UUID,
    site_id: uuid.UUID,
    event_at: datetime,
) -> None:
    """Acceptation dans la transaction métier ; repère des tardifs par (société, table cible, site)."""
    watermark = db.execute(
        text(
            "SELECT max(source_recorded_at) FROM ingestion_journal WHERE tenant_id = :t"
            " AND flow = 'FIELD_REPLAY' AND status = 'ACCEPTED' AND target_table = :e"
            " AND site_id = :s"
        ),
        {"t": trace.tenant_id, "e": target_table, "s": site_id},
    ).scalar_one_or_none()
    trace.site_id, trace.source_recorded_at = site_id, event_at
    trace.watermark_at = watermark
    trace.late = watermark is not None and event_at < watermark
    trace.outcome("ACCEPTED", target_table=target_table, target_id=target_id)
    trace.write(db)


def _note_context(session: Session, trace: IngestionTrace, work_order_id: uuid.UUID | None) -> None:
    """Note d'atelier, trace détachée : événement d'un rejeu relu dans le journal, site de l'ordre (RLS)."""
    if trace.status == "DUPLICATE":
        target = session.execute(
            text(
                "SELECT target_id FROM ingestion_journal WHERE tenant_id = app.current_tenant_id()"
                " AND flow = 'FIELD_REPLAY' AND status = 'ACCEPTED' AND contract_id = 'field-work-order-note'"
                " AND dedup_key = :k ORDER BY received_at LIMIT 1"
            ),
            {"k": trace.dedup_key},
        ).scalar_one_or_none()
        if target is not None:
            trace.target_table, trace.target_id = "work_order_event", target
    # Ordre d'une autre société invisible (RLS) : aucun site recopié.
    trace.site_id = session.execute(
        text("SELECT site_id FROM work_order WHERE work_order_id = :w"), {"w": work_order_id}
    ).scalar_one_or_none()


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
        work_order_id: uuid.UUID | None = None,
    ) -> None:
        if (entry == "work_order_note") != (work_order_id is not None):
            raise ValueError("une note d'atelier désigne son ordre de travail, et elle seule")
        self.auth = auth
        self.work_order_id = work_order_id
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
            # Note d'atelier : la clé désigne l'ordre de travail ; l'événement est relu dans le journal.
            same = owned.replay.resource_type == self.entry
            self.trace.outcome(
                "DUPLICATE",
                "DUPLICATE_KEY",
                target_table=self.entry if same and self.entry != "work_order_note" else None,
                target_id=owned.replay.resource_id if same else None,
            )
            return owned
        return replace(owned, on_complete=self._complete)

    def _complete(self, db: Session, status: int, resource_type: str, resource_id: uuid.UUID) -> None:
        """Dans la transaction métier, après finalisation de la clé (voir `idempotency.complete`)."""
        trace = self.trace
        if self.entry == "work_order_note":
            if resource_type != "work_order" or resource_id != self.work_order_id or status != 200:
                raise ValueError("ressource inattendue pour une note d'atelier")
            # Événement NOTED inséré par CETTE transaction (xmin), l'ordre étant verrouillé par le service.
            row = db.execute(
                text(
                    "SELECT e.work_order_event_id AS target_id, o.site_id, e.occurred_at AS event_at"
                    " FROM work_order_event e JOIN work_order o"
                    " ON o.tenant_id = e.tenant_id AND o.work_order_id = e.work_order_id"
                    " WHERE e.tenant_id = :t AND e.work_order_id = :id AND e.event_type = 'NOTED'"
                    " AND e.xmin = pg_current_xact_id()::xid"
                ),
                {"t": self.auth.tenant_id, "id": resource_id},
            ).one()
            accept(db, trace, "work_order_event", row.target_id, row.site_id, row.event_at)
            return
        if resource_type != self.entry:
            raise ValueError("type de ressource inattendu pour cette saisie terrain")
        row = db.execute(
            text(
                f"SELECT site_id, {EVENT_COLUMN[self.entry]} AS event_at FROM {self.entry}"  # noqa: S608
                f" WHERE tenant_id = :t AND {self.entry}_id = :id"
            ),
            {"t": self.auth.tenant_id, "id": resource_id},
        ).one()
        if status == 201:
            accept(db, trace, self.entry, resource_id, row.site_id, row.event_at)
            return
        # Renvoi identique d'une pesée déjà enregistrée (RM-074) : la clé désigne le ticket existant.
        trace.site_id, trace.source_recorded_at = row.site_id, row.event_at
        trace.outcome("DUPLICATE", "DUPLICATE_CONTENT", target_table=self.entry, target_id=resource_id)
        trace.write(db)

    def _contextualize(self, session: Session) -> None:
        set_tenant_context(session, self.auth.tenant_id)
        if self.entry == "work_order_note":
            _note_context(session, self.trace, self.work_order_id)
            return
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


# --- Événements et étapes de mission sous `client_event_id` (P12-11, migration 0120) ----------------------


def mission_event_key(client_event_id: uuid.UUID) -> str:
    """Clé pseudonyme, identique à celle que recalcule `app.field_replay_keyed_rows` (0120)."""
    return "e:" + hashlib.sha256(str(client_event_id).encode()).hexdigest()


def mission_event_digest(mission_id: uuid.UUID, event_type: str, client_event_id: uuid.UUID) -> str:
    """Ce que le service compare pour reconnaître un renvoi (mission, type, identifiant) ; recalculable."""
    return hashlib.sha256(f"{mission_id}:{event_type}:{client_event_id}".encode()).hexdigest()


class MissionEventReplay:
    """Envoi d'un événement de mission portant `client_event_id` : une ligne de journal par envoi autorisé.

    - `ACCEPTED` : écrite par le service dans la transaction de l'événement (`accepted`), `received_at` =
      instant d'enregistrement de l'événement (`mission_event.recorded_at`) : réconciliation exacte par jour ;
    - `DUPLICATE` / `DUPLICATE_KEY` : renvoi reconnu par le service (`duplicate`), même transaction ;
    - refus (`AppError`, ou unicité de l'identifiant client violée sur une autre mission) : session détachée ;
      identifiant déjà utilisé pour un autre type d'événement ou une autre mission : `IDEMPOTENCY_KEY_REUSED`.
    """

    def __init__(
        self,
        auth: Authorized,
        mission_id: uuid.UUID,
        *,
        event_type: str,
        client_event_id: uuid.UUID,
        occurred_at: datetime | None,
    ) -> None:
        self.auth = auth
        self.mission_id = mission_id
        self.occurred_at = occurred_at
        self.received_at = auth.clock.now()
        self.key_reused = False
        self.trace = IngestionTrace(
            flow="FIELD_REPLAY",
            tenant_id=auth.tenant_id,
            received_at=self.received_at,
            payload_digest=mission_event_digest(mission_id, event_type, client_event_id),
            source_recorded_at=occurred_at,
            dedup_key=mission_event_key(client_event_id),
            contract=contract_of("mission_event"),
        )

    def duplicate(self, db: Session, event_id: uuid.UUID, site_id: uuid.UUID) -> None:
        self.trace.site_id = site_id
        self.trace.outcome("DUPLICATE", "DUPLICATE_KEY", target_table="mission_event", target_id=event_id)
        self.trace.write(db)

    def conflict(self) -> None:
        """Identifiant déjà utilisé sur cette mission pour un autre type d'événement (refus qui suit)."""
        self.key_reused = True

    def accepted(self, db: Session, event_id: uuid.UUID, site_id: uuid.UUID) -> None:
        row = db.execute(
            text(
                "SELECT occurred_at, recorded_at FROM mission_event"
                " WHERE tenant_id = :t AND mission_event_id = :id"
            ),
            {"t": self.auth.tenant_id, "id": event_id},
        ).one()
        self.trace.received_at = row.recorded_at
        accept(db, self.trace, "mission_event", event_id, site_id, row.occurred_at)

    def _classify(self, exc: AppError | IntegrityError) -> tuple[Status, Reason]:
        if self.key_reused:
            return "REJECTED", "IDEMPOTENCY_KEY_REUSED"
        if isinstance(exc, IntegrityError):
            diag = getattr(exc.orig, "diag", None)
            if getattr(diag, "constraint_name", None) == "uq_me_client_event":
                return "REJECTED", "IDEMPOTENCY_KEY_REUSED"
            try:
                exc = map_integrity_error(exc)
            except IntegrityError:
                return "REJECTED", "BUSINESS_CONFLICT"
        return classify(
            exc, event_at=self.occurred_at, event_field="occurred_at", received_at=self.received_at
        )

    def _contextualize(self, session: Session) -> None:
        set_tenant_context(session, self.auth.tenant_id)
        # Mission d'une autre société invisible (RLS) : aucun site recopié.
        self.trace.site_id = session.execute(
            text("SELECT site_id FROM mission WHERE mission_id = :m"), {"m": self.mission_id}
        ).scalar_one_or_none()

    @contextmanager
    def guard(self) -> Iterator[None]:
        try:
            yield
        except (AppError, IntegrityError) as exc:
            # La transaction de la requête est annulée : une acceptation écrite avec elle disparaît aussi.
            status, reason = self._classify(exc)
            trace = self.trace
            trace.written = False
            trace.received_at, trace.source_recorded_at = self.received_at, self.occurred_at
            trace.watermark_at = trace.late = None
            trace.outcome(status, reason)
            trace.write_detached(self._contextualize)
            raise


# --- Rattrapage contrôlé du journal (commande `minefleet ingestion-field-backfill`) ------------------------

_KEYED = (
    " FROM app.field_replay_keyed_rows(CAST(:start AS date)::timestamp AT TIME ZONE 'UTC',"
    " (CAST(:end AS date) + 1)::timestamp AT TIME ZONE 'UTC') k"
)
# Acceptation déjà journalisée : par ligne cible, ou par clé pour une note d'atelier (0120).
_JOURNALED = (
    "EXISTS (SELECT 1 FROM ingestion_journal j WHERE j.tenant_id = app.current_tenant_id()"
    " AND j.flow = 'FIELD_REPLAY' AND j.status = 'ACCEPTED' AND j.target_table = k.target_table"
    " AND (j.target_id = k.target_id OR (k.target_table = 'work_order_event' AND j.dedup_key = k.dedup_key)))"
)
_BACKFILL = text(
    "INSERT INTO ingestion_journal (tenant_id, site_id, flow, channel, contract_id, contract_version,"
    " received_at, status, dedup_key, payload_digest, target_table, target_id)"
    " SELECT app.current_tenant_id(), k.site_id, 'FIELD_REPLAY', 'BACKFILL',"
    " CASE k.target_table WHEN 'work_order_event' THEN 'field-work-order-note'"
    " ELSE 'field-' || replace(k.target_table, '_', '-') END, 1, k.received_at, 'ACCEPTED',"
    " k.dedup_key, k.payload_digest, k.target_table, k.target_id"
    + _KEYED
    + " WHERE k.site_id IS NOT NULL AND k.target_id IS NOT NULL AND NOT "
    + _JOURNALED
    + " ON CONFLICT (tenant_id, target_table, target_id) WHERE flow = 'FIELD_REPLAY' AND status = 'ACCEPTED'"
    " DO NOTHING"
)
# Sans ligne cible : ligne métier disparue, ou note dont l'événement ne peut être désigné sans ambiguïté.
_COUNT = text(
    "SELECT count(*) FILTER (WHERE k.site_id IS NOT NULL AND k.target_id IS NOT NULL AND NOT "
    + _JOURNALED
    + ") AS missing,"
    " count(*) FILTER (WHERE k.site_id IS NULL OR k.target_id IS NULL) AS target_missing" + _KEYED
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
    """Reconstruit les acceptations manquantes depuis `idempotency_record` et, depuis 0120, depuis
    `mission_event` (identifiant client), contexte société déjà posé.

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
