"""Commandes `minefleet audit …` : entretien des partitions du journal d'audit (P8-04 tranche 1, DB-03).

minefleet audit ensure-partitions [--months-ahead 12]
    Crée les partitions mensuelles manquantes du mois courant à N mois après (1 à 36), par la fonction
    app.ensure_audit_partitions de la migration 0004. Idempotente. Rôle propriétaire du schéma
    (MF_OWNER_PASSWORD, comme les migrations). Codes : 0 succès, 2 refus, 3 échec base (rien n'est créé).
minefleet audit check-partitions [--min-months 3]
    Lecture seule, rôle applicatif : partition par défaut vide et couverture d'au moins M mois (1 à 36).
    Codes : 0 OK, 2 CRITIQUE, 3 indéterminé (base injoignable, paramètre invalide).
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.audit.partitions import (
    PartitionMaintenanceRefused,
    check_partitions,
    ensure_partitions,
)
from app.core.config import get_settings


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    audit = sub.add_parser("audit", help="entretien du journal d'audit")
    actions = audit.add_subparsers(dest="audit_command", required=True)
    ensure = actions.add_parser("ensure-partitions")
    ensure.add_argument("--months-ahead", type=int, default=12)
    check = actions.add_parser("check-partitions")
    check.add_argument("--min-months", type=int, default=3)


def _sqlstate(exc: SQLAlchemyError) -> str:
    return str(getattr(getattr(exc, "orig", None), "sqlstate", None) or type(exc).__name__)


def ensure(months_ahead: int) -> int:
    try:
        url = get_settings().database_url(owner=True)
    except RuntimeError as exc:
        print(f"Refusé : {exc}.", file=sys.stderr)
        return 2
    engine = create_engine(url, pool_size=1, max_overflow=0)
    try:
        with engine.begin() as conn:
            created = ensure_partitions(conn, months_ahead)
    except PartitionMaintenanceRefused as exc:
        print(f"Refusé : {exc}.", file=sys.stderr)
        return 2
    except SQLAlchemyError as exc:
        state = _sqlstate(exc)
        hint = (
            " : une ligne de audit_event_default tombe dans une plage à créer (procédure de redistribution"
            " du runbook)"
            if state == "23514"
            else ""
        )
        print(f"Échec : aucune partition créée (SQLSTATE {state}){hint}.", file=sys.stderr)
        return 3
    finally:
        engine.dispose()
    if created:
        print(f"Partitions d'audit créées ({len(created)}) : {', '.join(created)}")
    else:
        print(f"Partitions d'audit : aucune à créer (horizon {months_ahead} mois déjà couvert).")
    return 0


def check(min_months: int) -> int:
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            report = check_partitions(conn, min_months)
            conn.rollback()
    except PartitionMaintenanceRefused as exc:
        print(f"INDÉTERMINÉ : {exc}.", file=sys.stderr)
        return 3
    except SQLAlchemyError as exc:
        print(f"INDÉTERMINÉ : base injoignable ou erreur (SQLSTATE {_sqlstate(exc)}).", file=sys.stderr)
        return 3
    finally:
        engine.dispose()
    for line in report.lines():
        print(line)
    return 0 if report.ok else 2


def run(args: argparse.Namespace) -> int:
    if args.audit_command == "ensure-partitions":
        return ensure(args.months_ahead)
    if args.audit_command == "check-partitions":
        return check(args.min_months)
    return 1
