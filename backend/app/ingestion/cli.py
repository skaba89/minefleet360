"""Commandes d'exploitation du journal d'ingestion (P9-05) et de la normalisation incrémentale (P9-06).

minefleet ingestion-reconcile --tenant-id UUID --from AAAA-MM-JJ --to AAAA-MM-JJ
    Une ligne JSON par (jour UTC, flux, site) : acceptés, doublons, refusés, quarantaine, lignes de la table
    cible, acceptations sans ligne cible, lignes cibles sans journal. Rôle applicatif, contexte RLS de la
    société, transaction READ ONLY annulée. 31 jours au plus. Codes : 0 succès, 2 refus, 3 échec base.
    Aucun rejeu n'est lancé (procédure manuelle, DATA_ENGINEERING_ARCHITECTURE.md).

minefleet ingestion-normalize --tenant-id UUID [--flow gps|weighing|all] [--dry-run]
                              [--batch-size N] [--max-rows N]
    Normalisation incrémentale d'une société (DATA_ENGINEERING_ARCHITECTURE.md §9), depuis son curseur, par
    lots transactionnels, jusqu'à l'horizon ou au plafond de lignes lues. Rôle applicatif, RLS de la société,
    verrou consultatif par (société, flux). `--dry-run` : tout est annulé, le curseur ne bouge pas.
    Une ligne JSON par flux. Codes : 0 à jour, 1 travail restant (plafond atteint), 2 refus,
    3 échec base, 4 exécution déjà en cours. Rien n'est planifié par le dépôt.

minefleet ingestion-normalize-reconcile --tenant-id UUID --from AAAA-MM-JJ --to AAAA-MM-JJ
    Une ligne JSON par (jour UTC, flux, site) : lignes source, normalisées, en attente (après le curseur),
    manquantes (avant le curseur), périmées, retenues/mesurées. Lecture seule, 31 jours au plus.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.ingestion.normalization import (
    DEFAULT_BATCH,
    DEFAULT_MAX_ROWS,
    FLOWS,
    Flow,
    RunResult,
    normalize,
)
from app.ingestion.reconciliation import (
    NormalizationRow,
    ReconciliationRow,
    reconcile,
    reconcile_normalization,
)

COMMANDS = ("ingestion-reconcile", "ingestion-normalize", "ingestion-normalize-reconcile")
_FLOW_ARGS: dict[str, tuple[Flow, ...]] = {
    "gps": ("GPS_POSITION",),
    "weighing": ("WEIGHING_TICKET",),
    "all": FLOWS,
}


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    for name, label in (
        ("ingestion-reconcile", "réconciliation du journal d'ingestion"),
        ("ingestion-normalize-reconcile", "réconciliation source ↔ normalisé"),
    ):
        command = sub.add_parser(name, help=label)
        command.add_argument("--tenant-id", type=uuid.UUID, required=True)
        command.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
        command.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    normal = sub.add_parser("ingestion-normalize", help="normalisation incrémentale d'une société")
    normal.add_argument("--tenant-id", type=uuid.UUID, required=True)
    normal.add_argument("--flow", choices=tuple(_FLOW_ARGS), default="all")
    normal.add_argument("--dry-run", action="store_true")
    normal.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    normal.add_argument("--max-rows", type=int, default=DEFAULT_MAX_ROWS)


def _read_only[Row: (ReconciliationRow, NormalizationRow)](
    db: Session, tenant_id: uuid.UUID, read: Callable[..., list[Row]], *, start: date, end: date
) -> list[Row]:
    """Transaction en lecture seule sous le contexte de la société, annulée en fin de lecture."""
    try:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        set_tenant_context(db, tenant_id)
        return read(db, start=start, end=end)
    finally:
        db.rollback()


def reconcile_tenant(db: Session, tenant_id: uuid.UUID, *, start: date, end: date) -> list[ReconciliationRow]:
    return _read_only(db, tenant_id, reconcile, start=start, end=end)


def reconcile_normalization_tenant(
    db: Session, tenant_id: uuid.UUID, *, start: date, end: date
) -> list[NormalizationRow]:
    return _read_only(db, tenant_id, reconcile_normalization, start=start, end=end)


def normalize_tenant(tenant_id: uuid.UUID, flow: Flow, **options: Any) -> RunResult:
    """Normalisation d'une société : le contexte RLS posé sur chaque transaction est celui de `tenant_id`."""
    return normalize(tenant_id, flow, lambda db: set_tenant_context(db, tenant_id), **options)


def _run_normalize(args: argparse.Namespace) -> int:
    results: list[RunResult] = []
    try:
        for flow in _FLOW_ARGS[args.flow]:
            results.append(
                normalize_tenant(
                    args.tenant_id,
                    flow,
                    dry_run=args.dry_run,
                    batch_size=args.batch_size,
                    max_rows=args.max_rows,
                )
            )
    except ValueError as exc:
        print(f"Refusé : {exc}.", file=sys.stderr)
        return 2
    for result in results:
        print(json.dumps(result.as_json(), ensure_ascii=False, sort_keys=True))
    statuses = {r.status for r in results}
    if "FAILED" in statuses:
        return 3
    if "LOCKED" in statuses:
        return 4
    return 1 if "PARTIAL" in statuses else 0


def run(args: argparse.Namespace) -> int:
    if args.command == "ingestion-normalize":
        return _run_normalize(args)
    read = reconcile_tenant if args.command == "ingestion-reconcile" else reconcile_normalization_tenant
    db = new_session()
    try:
        rows = read(db, args.tenant_id, start=args.start, end=args.end)
    except ValueError as exc:
        print(f"Refusé : {exc}.", file=sys.stderr)
        return 2
    except SQLAlchemyError as exc:
        state = getattr(getattr(exc, "orig", None), "sqlstate", None) or type(exc).__name__
        print(f"Échec : réconciliation impossible (SQLSTATE {state}).", file=sys.stderr)
        return 3
    finally:
        db.close()
    for row in rows:
        print(json.dumps(row.as_json(), ensure_ascii=False, sort_keys=True))
    return 0
