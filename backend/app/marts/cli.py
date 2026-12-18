"""Commande de lecture des data marts (P9-07).

minefleet mart-read --tenant-id UUID --mart production|fuel|maintenance|availability
                    --from AAAA-MM-JJ --to AAAA-MM-JJ [--site-id UUID ...]
    Une ligne JSON par ligne du fait (jours locaux du site, bornes incluses), 366 jours au plus. Rôle
    applicatif, contexte RLS de la société, transaction READ ONLY annulée. Codes : 0 succès, 2 refus,
    3 échec base. Rien n'est écrit, rien n'est planifié.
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
from app.marts.read import MARTS, MartRow, read_mart

COMMANDS = ("mart-read",)


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    command = sub.add_parser("mart-read", help="lecture d'un data mart (fait journalier)")
    command.add_argument("--tenant-id", type=uuid.UUID, required=True)
    command.add_argument("--mart", choices=MARTS, required=True)
    command.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    command.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    command.add_argument("--site-id", dest="site_ids", type=uuid.UUID, action="append", default=None)


def read_tenant(
    db: Session,
    tenant_id: uuid.UUID,
    mart: str,
    *,
    start: date,
    end: date,
    site_ids: list[uuid.UUID] | None = None,
) -> list[MartRow]:
    """Lecture sous le contexte de `tenant_id`, transaction en lecture seule annulée en fin de lecture."""
    try:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        set_tenant_context(db, tenant_id)
        return read_mart(db, mart, start=start, end=end, site_ids=site_ids)
    finally:
        db.rollback()


def run(args: argparse.Namespace) -> int:
    db = new_session()
    try:
        rows = read_tenant(
            db, args.tenant_id, args.mart, start=args.start, end=args.end, site_ids=args.site_ids
        )
    except ValueError as exc:
        print(f"Refusé : {exc}.", file=sys.stderr)
        return 2
    except SQLAlchemyError as exc:
        state = getattr(getattr(exc, "orig", None), "sqlstate", None) or type(exc).__name__
        print(f"Échec : lecture du data mart impossible (SQLSTATE {state}).", file=sys.stderr)
        return 3
    finally:
        db.close()
    for row in rows:
        print(json.dumps(row.as_json(), ensure_ascii=False, sort_keys=True))
    return 0
