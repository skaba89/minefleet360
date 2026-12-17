"""Commande `minefleet ingestion-reconcile` : réconciliation lecture seule du journal d'ingestion (P9-05).

minefleet ingestion-reconcile --tenant-id UUID --from AAAA-MM-JJ --to AAAA-MM-JJ
    Une ligne JSON par (jour UTC, flux, site) : acceptés, doublons, refusés, quarantaine, lignes de la table
    cible, acceptations sans ligne cible, lignes cibles sans journal. Rôle applicatif, contexte RLS de la
    société, transaction READ ONLY annulée. 31 jours au plus. Codes : 0 succès, 2 refus, 3 échec base.
    Aucun rejeu n'est lancé (procédure manuelle, DATA_ENGINEERING_ARCHITECTURE.md).
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import date

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.ingestion.reconciliation import ReconciliationRow, reconcile


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    command = sub.add_parser("ingestion-reconcile", help="réconciliation du journal d'ingestion")
    command.add_argument("--tenant-id", type=uuid.UUID, required=True)
    command.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    command.add_argument("--to", dest="end", type=date.fromisoformat, required=True)


def reconcile_tenant(db: Session, tenant_id: uuid.UUID, *, start: date, end: date) -> list[ReconciliationRow]:
    """Transaction en lecture seule sous le contexte de la société, annulée en fin de lecture."""
    try:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        set_tenant_context(db, tenant_id)
        return reconcile(db, start=start, end=end)
    finally:
        db.rollback()


def run(args: argparse.Namespace) -> int:
    db = new_session()
    try:
        rows = reconcile_tenant(db, args.tenant_id, start=args.start, end=args.end)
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
