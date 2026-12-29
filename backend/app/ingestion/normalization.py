"""Normalisation incrémentale, idempotente et reprenable (FINAL99 P9-06, migration 0115).

Deux flux, par société :

- `GPS_POSITION` : chaque position de `fleet_gps_position` reçoit une ligne `gps_position_normalized`
  (qualité du point, point retenu précédent, segment, trou de signal, arrivée hors ordre), calculée avec les
  règles de `app/fleet/gps_history.py` (`classify`, `haversine_m`, `GAP`) appliquées en chaîne dans l'ordre
  d'enregistrement de l'engin. Aucune coordonnée n'est recopiée.
- `WEIGHING_TICKET` : chaque ticket de pesée reçoit une ligne `weighing_ticket_normalized` (statut résolu
  depuis les décisions, chaîne de corrections résolue).

Principes :

- **Curseur** par société et par flux (`normalization_watermark`) sur un instant **serveur** et l'identifiant
  de la ligne source : réception pour le GPS, enregistrement du ticket ou de la décision pour les pesées. Un
  événement tardif (instant métier ancien, reçu maintenant) est donc vu au passage suivant, quel que soit son
  retard.
- **Horizon** = maintenant − `COMMIT_LAG` : une transaction encore ouverte avec un instant plus ancien a le
  temps de se valider ; chaque exécution **relit** en plus `REPROCESS_WINDOW` avant le curseur (valeurs de
  travail).
- **Idempotence** : écriture `INSERT … ON CONFLICT DO UPDATE … WHERE … IS DISTINCT FROM`, indexée par la
  ligne source ; deux exécutions donnent les mêmes lignes, et une ligne inchangée n'est pas réécrite.
- **Reprise** : un lot = une transaction (lignes normalisées + curseur). Un échec annule le lot en cours
  seulement ; la reprise repart du dernier lot validé. Aucun compteur cumulé : rien ne peut être compté deux
  fois.
- **Hors ordre** (GPS) : un point arrivé après des points plus récents de l'engin fait recalculer la chaîne
  de l'engin depuis le dernier point retenu antérieur (« ancre ») ; les points déjà normalisés qui suivent
  sont réécrits s'ils changent.
- **Verrou consultatif** de session par (société, flux), tenu sur une connexion dédiée pendant toute
  l'exécution : une seconde exécution simultanée s'arrête aussitôt (`LOCKED`) sans rien écrire.
- **À blanc** : tous les lots dans une seule transaction, annulée à la fin ; curseur inchangé.
- Rien n'est planifié : l'activation (timer) est une décision du propriétaire.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import get_engine, new_session
from app.fleet.gps_history import GAP, classify, haversine_m

# Pose le contexte société (RLS) sur une session, dans sa transaction courante. Fourni par l'appelant autorisé
# (`app/ingestion/cli.py`, règle d'architecture ADR-002), comme pour `IngestionTrace.write_detached`.
Contextualize = Callable[[Session], None]

Flow = Literal["GPS_POSITION", "WEIGHING_TICKET"]
FLOWS: tuple[Flow, ...] = ("GPS_POSITION", "WEIGHING_TICKET")
RunStatus = Literal["UP_TO_DATE", "PARTIAL", "LOCKED", "FAILED"]

# Versions des règles de normalisation : toute modification d'une règle change la version, et le passage
# suivant
# repart du début (curseur remis à zéro) pour que toutes les lignes portent la même version.
# gps-norm-2 (29-12, décision D1) : le premier point retenu d'un engin doit être confirmé par le suivant.
RULE_VERSIONS: dict[Flow, str] = {"GPS_POSITION": "gps-norm-2", "WEIGHING_TICKET": "weighing-norm-1"}

# Valeurs de travail (non qualifiées sur des volumes réels, DATA_ENGINEERING_ARCHITECTURE.md §9).
COMMIT_LAG = timedelta(minutes=2)
REPROCESS_WINDOW = timedelta(minutes=15)
# Retard maximal d'un point GPS accepté (traceur : 24 h, `valid_gps_position`) : borne de recherche du
# contexte
# quand aucun point retenu antérieur n'est encore normalisé pour l'engin.
GPS_LATE_WINDOW = timedelta(hours=24)

DEFAULT_BATCH = 2_000
MAX_BATCH = 10_000
DEFAULT_MAX_ROWS = 50_000
MAX_ROWS = 500_000
NIL = uuid.UUID(int=0)

Key = tuple[datetime, uuid.UUID]


@dataclass
class RunResult:
    tenant_id: uuid.UUID
    flow: Flow
    rule_version: str
    dry_run: bool
    status: RunStatus = "UP_TO_DATE"
    batches: int = 0
    rows_read: int = 0
    rows_written: int = 0
    horizon_at: datetime | None = None
    cursor_at: datetime | None = None
    duration_s: float = 0.0
    error_code: str | None = None
    notes: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, object]:
        data = asdict(self)
        data["tenant_id"] = str(self.tenant_id)
        for name in ("horizon_at", "cursor_at"):
            value = getattr(self, name)
            data[name] = value.isoformat() if value is not None else None
        data["duration_s"] = round(self.duration_s, 3)
        return data


def lock_key(tenant_id: uuid.UUID, flow: Flow) -> str:
    return f"minefleet.normalization/{tenant_id}/{flow}"


def try_lock(conn: Connection, tenant_id: uuid.UUID, flow: Flow) -> bool:
    """Verrou consultatif de session (connexion dédiée), libéré à `unlock` ou à la fermeture de la
    connexion."""
    return bool(
        conn.execute(
            text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), {"k": lock_key(tenant_id, flow)}
        ).scalar_one()
    )


def unlock(conn: Connection, tenant_id: uuid.UUID, flow: Flow) -> None:
    conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), {"k": lock_key(tenant_id, flow)})


# --- Curseur ------------------------------------------------------------------------------------------------


def _watermark(db: Session, tenant_id: uuid.UUID, flow: Flow) -> Any:
    db.execute(
        text(
            "INSERT INTO normalization_watermark (tenant_id, flow, rule_version) VALUES (:t, :f, :r)"
            " ON CONFLICT (tenant_id, flow) DO NOTHING"
        ),
        {"t": tenant_id, "f": flow, "r": RULE_VERSIONS[flow]},
    )
    return db.execute(
        text(
            "SELECT rule_version, cursor_at, cursor_id FROM normalization_watermark"
            " WHERE tenant_id = :t AND flow = :f FOR UPDATE"
        ),
        {"t": tenant_id, "f": flow},
    ).one()


def _save_watermark(
    db: Session,
    tenant_id: uuid.UUID,
    flow: Flow,
    cursor: Key | None,
    *,
    horizon: datetime,
    started: datetime,
    status: str | None,
    rows: int,
) -> None:
    db.execute(
        text(
            "UPDATE normalization_watermark SET rule_version = :r, cursor_at = :ca, cursor_id = :ci,"
            " horizon_at = :h, last_run_started_at = :s, last_run_finished_at = CASE WHEN CAST(:st AS text)"
            " IS NULL THEN last_run_finished_at ELSE clock_timestamp() END, last_run_status = coalesce("
            "CAST(:st AS text), last_run_status), last_run_rows = :n, last_error_code = NULL, updated_at ="
            " clock_timestamp()"
            " WHERE tenant_id = :t AND flow = :f"
        ),
        {
            "t": tenant_id,
            "f": flow,
            "r": RULE_VERSIONS[flow],
            "ca": cursor[0] if cursor else None,
            "ci": cursor[1] if cursor else None,
            "h": horizon,
            "s": started,
            "st": status,
            "n": rows,
        },
    )


def _record_failure(
    contextualize: Contextualize, tenant_id: uuid.UUID, flow: Flow, started: datetime, code: str
) -> None:
    """Bilan d'échec dans une transaction à part ; le curseur reste celui du dernier lot validé."""
    try:
        with new_session() as db:
            contextualize(db)
            db.execute(
                text(
                    "UPDATE normalization_watermark SET last_run_started_at = :s,"
                    " last_run_finished_at = clock_timestamp(), last_run_status = 'FAILED',"
                    " last_error_code = :c, updated_at = clock_timestamp() WHERE tenant_id = :t AND flow = :f"
                ),
                {"t": tenant_id, "f": flow, "s": started, "c": code},
            )
            db.commit()
    except SQLAlchemyError:
        pass  # le code de retour de la commande signale déjà l'échec


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


# --- GPS ----------------------------------------------------------------------------------------------------

_GPS_COLUMNS = (
    "p.gps_position_id, p.vehicle_id, p.site_id, p.source, p.latitude, p.longitude, p.accuracy_m,"
    " p.recorded_at, p.received_at"
)

_GPS_UPSERT = text(
    "INSERT INTO gps_position_normalized (tenant_id, gps_position_id, vehicle_id, site_id, source,"
    " recorded_at,"
    " received_at, delay_s, quality, arrived_out_of_order, prev_retained_position_id, segment_s, segment_m,"
    " gap_before, rule_version, normalized_at)"
    " SELECT :t, u.id, u.vehicle, u.site, u.source, u.recorded, u.received, u.delay, u.quality, u.ooo,"
    " u.prev,"
    " u.seg_s, u.seg_m, u.gap, :r, clock_timestamp()"
    " FROM unnest(CAST(:ids AS uuid[]), CAST(:vehicles AS uuid[]), CAST(:sites AS uuid[]),"
    " CAST(:sources AS text[]), CAST(:recorded AS timestamptz[]), CAST(:received AS timestamptz[]),"
    " CAST(:delays AS integer[]), CAST(:qualities AS text[]), CAST(:ooos AS boolean[]),"
    " CAST(:prevs AS uuid[]), CAST(:seg_s AS double precision[]), CAST(:seg_m AS double precision[]),"
    " CAST(:gaps AS boolean[]))"
    " AS u(id, vehicle, site, source, recorded, received, delay, quality, ooo, prev, seg_s, seg_m, gap)"
    " ON CONFLICT (tenant_id, gps_position_id) DO UPDATE SET quality = EXCLUDED.quality,"
    " arrived_out_of_order = EXCLUDED.arrived_out_of_order,"
    " prev_retained_position_id = EXCLUDED.prev_retained_position_id, segment_s = EXCLUDED.segment_s,"
    " segment_m = EXCLUDED.segment_m, gap_before = EXCLUDED.gap_before, rule_version = EXCLUDED.rule_version,"
    " normalized_at = EXCLUDED.normalized_at"
    " WHERE (gps_position_normalized.quality, gps_position_normalized.arrived_out_of_order,"
    " gps_position_normalized.prev_retained_position_id, gps_position_normalized.segment_s,"
    " gps_position_normalized.segment_m, gps_position_normalized.gap_before,"
    " gps_position_normalized.rule_version)"
    " IS DISTINCT FROM (EXCLUDED.quality, EXCLUDED.arrived_out_of_order, EXCLUDED.prev_retained_position_id,"
    " EXCLUDED.segment_s, EXCLUDED.segment_m, EXCLUDED.gap_before, EXCLUDED.rule_version)"
)


def gps_chain(points: Sequence[Any], *, first_confirmed: bool = False) -> list[dict[str, Any]]:
    """Normalise une chaîne de points d'un engin triés par (enregistrement, identifiant). Calcul pur.

    Le premier point de la chaîne sert de référence (ancre ou début de contexte) : son point précédent est
    inconnu ici. `arrived_out_of_order` : un point enregistré plus tard dans la chaîne a été reçu avant lui.
    `first_confirmed` : le premier point est une ancre confirmée (retenue avec un précédent), jamais remise en
    cause ; sinon un premier point démenti par deux points suivants cohérents est écarté (D1).
    """
    qualities = classify(list(points), first_confirmed=first_confirmed)
    out: list[dict[str, Any]] = []
    later_min_received: datetime | None = None
    ooo = [False] * len(points)
    for i in range(len(points) - 1, -1, -1):
        p = points[i]
        ooo[i] = later_min_received is not None and later_min_received < p.received_at
        later_min_received = (
            p.received_at if later_min_received is None else min(later_min_received, p.received_at)
        )
    prev: Any | None = None
    for p, quality, late in zip(points, qualities, ooo, strict=True):
        seg_s: float | None = None
        seg_m: float | None = None
        gap = False
        if quality == "OK" and prev is not None:
            elapsed = p.recorded_at - prev.recorded_at
            gap = elapsed > GAP
            if not gap:
                seg_s = elapsed.total_seconds()
                if seg_s > 0:
                    seg_m = round(haversine_m(prev.latitude, prev.longitude, p.latitude, p.longitude), 1)
        out.append(
            {
                "id": p.gps_position_id,
                "vehicle": p.vehicle_id,
                "site": p.site_id,
                "source": p.source,
                "recorded": p.recorded_at,
                "received": p.received_at,
                "delay": int((p.received_at - p.recorded_at).total_seconds()),
                "quality": quality,
                "ooo": late,
                "prev": prev.gps_position_id if prev is not None else None,
                "seg_s": seg_s,
                "seg_m": seg_m,
                "gap": gap,
            }
        )
        if quality == "OK":
            prev = p
    return out


def _gps_batch(
    db: Session, tenant_id: uuid.UUID, after: Key, horizon: datetime, limit: int
) -> tuple[int, int, Key | None]:
    changed = db.execute(
        text(
            "SELECT gps_position_id, vehicle_id, recorded_at, received_at FROM fleet_gps_position"
            " WHERE tenant_id = :t AND (received_at, gps_position_id) > (:a, :i) AND received_at <= :h"
            " ORDER BY received_at, gps_position_id LIMIT :n"
        ),
        {"t": tenant_id, "a": after[0], "i": after[1], "h": horizon, "n": limit},
    ).all()
    if not changed:
        return 0, 0, None
    by_vehicle: dict[uuid.UUID, list[Any]] = defaultdict(list)
    for row in changed:
        by_vehicle[row.vehicle_id].append(row)
    rows: list[dict[str, Any]] = []
    for vehicle_id, items in by_vehicle.items():
        t0 = min(r.recorded_at for r in items)
        t_max = max(r.recorded_at for r in items)
        # Ancre : dernier point retenu CONFIRMÉ (retenu avec un précédent) avant le lot (D1, gps-norm-2).
        anchor = db.execute(
            text(
                "SELECT recorded_at, gps_position_id FROM gps_position_normalized WHERE tenant_id = :t"
                " AND vehicle_id = :v AND quality = 'OK' AND prev_retained_position_id IS NOT NULL"
                " AND recorded_at < :t0"
                " ORDER BY recorded_at DESC, gps_position_id DESC LIMIT 1"
            ),
            {"t": tenant_id, "v": vehicle_id, "t0": t0},
        ).one_or_none()
        # Sans ancre confirmée : premier point retenu de l'engin, jamais confirmé, encore révisable. La chaîne
        # part de lui ; lui et les points normalisés qui le suivent sont réécrits (précédent dans la chaîne).
        provisional = (
            None
            if anchor is not None
            else db.execute(
                text(
                    "SELECT recorded_at, gps_position_id FROM gps_position_normalized WHERE tenant_id = :t"
                    " AND vehicle_id = :v AND quality = 'OK' AND prev_retained_position_id IS NULL"
                    " AND recorded_at < :t0"
                    " ORDER BY recorded_at DESC, gps_position_id DESC LIMIT 1"
                ),
                {"t": tenant_id, "v": vehicle_id, "t0": t0},
            ).one_or_none()
        )
        if anchor is not None:
            lower: Key = (anchor.recorded_at, anchor.gps_position_id)
        elif provisional is not None:
            lower = (provisional.recorded_at, provisional.gps_position_id)
        else:
            lower = (t0 - GPS_LATE_WINDOW, NIL)
        # Chaîne : points de l'engin depuis l'ancre, reçus avant l'horizon, jusqu'au dernier point du lot
        # ou, au-delà, jusqu'au dernier point déjà normalisé (à réécrire s'il change). Les points
        # intermédiaires pas encore normalisés restent dans la chaîne comme contexte : sans eux, un point
        # déjà normalisé serait réécrit avec un précédent erroné jusqu'au lot suivant (les lots suivent
        # l'ordre de réception, pas d'enregistrement). Ils ne sont pas écrits ici : ils viendront dans
        # leur lot.
        points = db.execute(
            text(
                f"SELECT {_GPS_COLUMNS}, n.gps_position_id IS NOT NULL AS normalized"  # noqa: S608
                " FROM fleet_gps_position p"
                " LEFT JOIN gps_position_normalized n"
                " ON n.tenant_id = p.tenant_id AND n.gps_position_id = p.gps_position_id"
                " WHERE p.tenant_id = :t AND p.vehicle_id = :v AND (p.recorded_at, p.gps_position_id) >="
                " (:la, :li)"
                " AND p.received_at <= :h AND p.recorded_at <= GREATEST(:tmax, ("
                "  SELECT max(m.recorded_at) FROM gps_position_normalized m"
                "  WHERE m.tenant_id = :t AND m.vehicle_id = :v))"
                " ORDER BY p.recorded_at, p.gps_position_id"
            ),
            {"t": tenant_id, "v": vehicle_id, "la": lower[0], "li": lower[1], "h": horizon, "tmax": t_max},
        ).all()
        normalized = {p.gps_position_id for p in points if p.normalized}
        for item in gps_chain(points, first_confirmed=anchor is not None):
            # L'ancre n'est pas réécrite (son précédent est hors chaîne) ; sans ancre ni point provisoire, le
            # contexte antérieur au premier point du lot sert seulement de référence. Depuis un point
            # provisoire, le contexte déjà normalisé est réécrit : la chaîne part du premier point retenu.
            if anchor is not None and item["id"] == anchor.gps_position_id:
                continue
            revisable = provisional is not None and item["id"] in normalized
            if anchor is None and item["recorded"] < t0 and not revisable:
                continue
            # Contexte postérieur au lot, pas encore normalisé : sera écrit dans son propre lot.
            if item["recorded"] > t_max and item["id"] not in normalized:
                continue
            rows.append(item)
    written = 0
    if rows:
        params = {
            "t": tenant_id,
            "r": RULE_VERSIONS["GPS_POSITION"],
            "ids": [r["id"] for r in rows],
            "vehicles": [r["vehicle"] for r in rows],
            "sites": [r["site"] for r in rows],
            "sources": [r["source"] for r in rows],
            "recorded": [r["recorded"] for r in rows],
            "received": [r["received"] for r in rows],
            "delays": [r["delay"] for r in rows],
            "qualities": [r["quality"] for r in rows],
            "ooos": [r["ooo"] for r in rows],
            "prevs": [r["prev"] for r in rows],
            "seg_s": [r["seg_s"] for r in rows],
            "seg_m": [r["seg_m"] for r in rows],
            "gaps": [r["gap"] for r in rows],
        }
        written = _rowcount(db.execute(_GPS_UPSERT, params))
    last = changed[-1]
    return len(changed), written, (last.received_at, last.gps_position_id)


# --- Pesées -------------------------------------------------------------------------------------------------

# Événements de changement d'un ticket, en instant serveur : son enregistrement, une décision, son
# remplacement
# par un ticket correctif.
_WEIGHING_CHANGES = text(
    "SELECT changed_at, ticket_id FROM ("
    " SELECT recorded_at AS changed_at, weighing_ticket_id AS ticket_id FROM weighing_ticket WHERE tenant_id"
    " = :t"
    " UNION ALL SELECT recorded_at, replaces_ticket_id FROM weighing_ticket"
    "  WHERE tenant_id = :t AND replaces_ticket_id IS NOT NULL"
    " UNION ALL SELECT decided_at, weighing_ticket_id FROM weighing_ticket_decision WHERE tenant_id = :t) e"
    " WHERE (changed_at, ticket_id) > (:a, :i) AND changed_at <= :h ORDER BY changed_at, ticket_id LIMIT :n"
)

_WEIGHING_UPSERT = text(
    "WITH RECURSIVE chain AS ("
    " SELECT t.weighing_ticket_id AS id, t.weighing_ticket_id AS cur, t.replaces_ticket_id AS parent, 0 AS"
    " depth"
    " FROM weighing_ticket t WHERE t.tenant_id = :t AND t.weighing_ticket_id = ANY(CAST(:ids AS uuid[]))"
    " UNION ALL SELECT c.id, p.weighing_ticket_id, p.replaces_ticket_id, c.depth + 1 FROM chain c"
    " JOIN weighing_ticket p ON p.tenant_id = :t AND p.weighing_ticket_id = c.parent WHERE c.depth < 1000"
    "), roots AS (SELECT DISTINCT ON (id) id, cur AS root, depth FROM chain ORDER BY id, depth DESC),"
    " facts AS ("
    " SELECT t.*, r.root, r.depth,"
    " EXISTS (SELECT 1 FROM weighing_ticket_decision d WHERE d.tenant_id = t.tenant_id"
    "  AND d.weighing_ticket_id = t.weighing_ticket_id AND d.decision = 'VOIDED') AS voided,"
    " EXISTS (SELECT 1 FROM weighing_ticket_decision d WHERE d.tenant_id = t.tenant_id"
    "  AND d.weighing_ticket_id = t.weighing_ticket_id AND d.decision = 'APPROVED') AS approved,"
    " (SELECT x.weighing_ticket_id FROM weighing_ticket x WHERE x.tenant_id = t.tenant_id"
    "  AND x.replaces_ticket_id = t.weighing_ticket_id) AS replaced_by,"
    " greatest(t.recorded_at,"
    "  (SELECT max(d.decided_at) FROM weighing_ticket_decision d WHERE d.tenant_id = t.tenant_id"
    "   AND d.weighing_ticket_id = t.weighing_ticket_id),"
    "  (SELECT max(x.recorded_at) FROM weighing_ticket x WHERE x.tenant_id = t.tenant_id"
    "   AND x.replaces_ticket_id = t.weighing_ticket_id)) AS last_change"
    " FROM weighing_ticket t JOIN roots r ON r.id = t.weighing_ticket_id WHERE t.tenant_id = :t),"
    " resolved AS (SELECT f.*, CASE WHEN f.voided THEN 'VOIDED'"
    "  WHEN f.source = 'MANUAL_DEGRADED' AND NOT f.approved THEN 'PENDING_APPROVAL' ELSE 'VALID' END AS"
    " status"
    " FROM facts f)"
    " INSERT INTO weighing_ticket_normalized (tenant_id, weighing_ticket_id, site_id, mission_id,"
    " rotation_id,"
    " vehicle_id, weighed_at, recorded_at, source, net_kg, status, counts_as_measured, root_ticket_id,"
    " correction_rank, replaced_by_ticket_id, last_change_at, rule_version, normalized_at)"
    " SELECT tenant_id, weighing_ticket_id, site_id, mission_id, rotation_id, vehicle_id, weighed_at,"
    " recorded_at,"
    " source, net_kg, status, status = 'VALID', root, depth, replaced_by, last_change, :r, clock_timestamp()"
    " FROM resolved"
    " ON CONFLICT (tenant_id, weighing_ticket_id) DO UPDATE SET status = EXCLUDED.status,"
    " counts_as_measured = EXCLUDED.counts_as_measured, root_ticket_id = EXCLUDED.root_ticket_id,"
    " correction_rank = EXCLUDED.correction_rank, replaced_by_ticket_id = EXCLUDED.replaced_by_ticket_id,"
    " last_change_at = EXCLUDED.last_change_at, rule_version = EXCLUDED.rule_version,"
    " normalized_at = EXCLUDED.normalized_at"
    " WHERE (weighing_ticket_normalized.status, weighing_ticket_normalized.root_ticket_id,"
    " weighing_ticket_normalized.correction_rank, weighing_ticket_normalized.replaced_by_ticket_id,"
    " weighing_ticket_normalized.last_change_at, weighing_ticket_normalized.rule_version)"
    " IS DISTINCT FROM (EXCLUDED.status, EXCLUDED.root_ticket_id, EXCLUDED.correction_rank,"
    " EXCLUDED.replaced_by_ticket_id, EXCLUDED.last_change_at, EXCLUDED.rule_version)"
)


def _weighing_batch(
    db: Session, tenant_id: uuid.UUID, after: Key, horizon: datetime, limit: int
) -> tuple[int, int, Key | None]:
    changes = db.execute(
        _WEIGHING_CHANGES, {"t": tenant_id, "a": after[0], "i": after[1], "h": horizon, "n": limit}
    ).all()
    if not changes:
        return 0, 0, None
    ids = sorted({c.ticket_id for c in changes})
    written = _rowcount(
        db.execute(_WEIGHING_UPSERT, {"t": tenant_id, "ids": ids, "r": RULE_VERSIONS["WEIGHING_TICKET"]})
    )
    last = changes[-1]
    return len(changes), written, (last.changed_at, last.ticket_id)


_BATCHES: dict[Flow, Callable[[Session, uuid.UUID, Key, datetime, int], tuple[int, int, Key | None]]] = {
    "GPS_POSITION": _gps_batch,
    "WEIGHING_TICKET": _weighing_batch,
}


# --- Exécution ----------------------------------------------------------------------------------------------


def _error_code(exc: BaseException) -> str:
    code = getattr(getattr(exc, "orig", None), "sqlstate", None) or type(exc).__name__
    return str(code)[:64]


def normalize(
    tenant_id: uuid.UUID,
    flow: Flow,
    contextualize: Contextualize,
    *,
    dry_run: bool = False,
    batch_size: int = DEFAULT_BATCH,
    max_rows: int = DEFAULT_MAX_ROWS,
    now: datetime | None = None,
) -> RunResult:
    """`contextualize` doit poser le contexte de `tenant_id` (voir `app.ingestion.cli.normalize_tenant`).

    Traite le flux d'une société jusqu'à l'horizon ou `max_rows` lignes source lues. Ne lève pas sur une
    erreur de base : le résultat porte `FAILED` et le code d'erreur (SQLSTATE), jamais de valeur."""
    if flow not in FLOWS:
        raise ValueError("flux inconnu")
    if not 1 <= batch_size <= MAX_BATCH or not 1 <= max_rows <= MAX_ROWS:
        raise ValueError(f"lot entre 1 et {MAX_BATCH}, plafond entre 1 et {MAX_ROWS}")
    result = RunResult(tenant_id=tenant_id, flow=flow, rule_version=RULE_VERSIONS[flow], dry_run=dry_run)
    clock = time.perf_counter()
    lock_conn = get_engine().connect()
    try:
        if not try_lock(lock_conn, tenant_id, flow):
            lock_conn.rollback()
            result.status = "LOCKED"
            return result
        lock_conn.commit()  # le verrou de session survit à la transaction de la connexion dédiée
        try:
            _run(result, contextualize, batch_size=batch_size, max_rows=max_rows, now=now)
        finally:
            unlock(lock_conn, tenant_id, flow)
            lock_conn.commit()
    finally:
        lock_conn.close()
        result.duration_s = time.perf_counter() - clock
    return result


def _run(
    result: RunResult, contextualize: Contextualize, *, batch_size: int, max_rows: int, now: datetime | None
) -> None:
    tenant_id, flow, dry_run = result.tenant_id, result.flow, result.dry_run
    process = _BATCHES[flow]
    db = new_session()
    started: datetime | None = None
    try:
        contextualize(db)
        started = db.execute(text("SELECT clock_timestamp()")).scalar_one()
        horizon = (now or started) - COMMIT_LAG
        result.horizon_at = horizon
        mark = _watermark(db, tenant_id, flow)
        saved: Key | None = (mark.cursor_at, mark.cursor_id) if mark.cursor_at is not None else None
        if mark.rule_version != RULE_VERSIONS[flow]:
            result.notes.append(
                f"version de règle {mark.rule_version} → {RULE_VERSIONS[flow]} : reprise du début"
            )
            saved = None
        after: Key = (saved[0] - REPROCESS_WINDOW, NIL) if saved else (datetime.min.replace(tzinfo=UTC), NIL)
        cursor = saved
        while result.rows_read < max_rows:
            if result.batches:
                # Lot suivant : nouvelle transaction (à blanc : même transaction), contexte et curseur
                # reposés.
                contextualize(db)
                _watermark(db, tenant_id, flow)
            read, written, last = process(
                db, tenant_id, after, horizon, min(batch_size, max_rows - result.rows_read)
            )
            if last is None:
                break
            result.batches += 1
            result.rows_read += read
            result.rows_written += written
            after = last
            if cursor is None or last > cursor:
                cursor = last
            if not dry_run:
                _save_watermark(
                    db,
                    tenant_id,
                    flow,
                    cursor,
                    horizon=horizon,
                    started=started,
                    status=None,
                    rows=result.rows_read,
                )
                db.commit()
        else:
            result.status = "PARTIAL"
        if result.status != "PARTIAL":
            result.status = "UP_TO_DATE"
        result.cursor_at = cursor[0] if cursor else None
        if dry_run:
            db.rollback()
        else:
            contextualize(db)
            _watermark(db, tenant_id, flow)
            _save_watermark(
                db,
                tenant_id,
                flow,
                cursor,
                horizon=horizon,
                started=started,
                status=result.status,
                rows=result.rows_read,
            )
            db.commit()
    except Exception as exc:  # noqa: BLE001 — tout échec annule le lot en cours et laisse le curseur validé
        db.rollback()
        result.status = "FAILED"
        result.error_code = _error_code(exc)
        if not dry_run and started is not None:
            _record_failure(contextualize, tenant_id, flow, started, result.error_code)
    finally:
        db.close()
