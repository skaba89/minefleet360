"""Entretien des partitions mensuelles du journal d'audit (P8-04 tranche 1, écart DB-03).

La migration 0004 crée `audit_event` partitionnée par mois, une partition par défaut et la fonction
`app.ensure_audit_partitions(n)` qui crée les partitions manquantes du mois courant à n mois après, avec
RLS activée et forcée et sans aucun droit pour `PUBLIC` ni `mf_app`. Index, triggers d'ajout seul (lignes)
et politiques sont portés par la table mère : PostgreSQL clone index et triggers de ligne sur chaque
partition, et les politiques de la mère s'appliquent aux lectures et écritures passant par elle.

`ensure_partitions` réutilise donc cette fonction telle quelle (mêmes bornes, mêmes droits, même RLS que
les partitions créées par 0004) avec le rôle propriétaire du schéma, comme les migrations : un autre rôle
(super-utilisateur compris) deviendrait propriétaire des nouvelles partitions, d'où le refus. Elle ne
modifie ni ne supprime aucune partition existante et ne déplace aucune ligne.

`check_partitions` est en lecture seule (catalogue uniquement, rôle applicatif suffisant) : la partition
par défaut doit être vide et chaque mois, du mois courant à M mois après, doit avoir sa partition avec les
bornes attendues. La partition par défaut a la RLS forcée sans politique : ni `mf_app` ni le propriétaire
(sans BYPASSRLS) ne peuvent en compter les lignes. Le test porte donc sur sa taille physique : 0 octet
signifie qu'aucune ligne n'y a jamais été écrite (le journal est en ajout seul) ; une taille non nulle
signale une écriture, validée ou annulée, à examiner (une écriture annulée disparaît au prochain VACUUM).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import Connection, text

MAX_MONTHS_AHEAD = 36
_SCAN_MONTHS = 120
_LOCK_KEY = "minefleet.audit.ensure_partitions"

_PARTITIONS = text(
    "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid"
    " WHERE i.inhparent = 'public.audit_event'::regclass ORDER BY c.relname"
)

# Même nom et mêmes bornes que app.ensure_audit_partitions (0004), comparés dans la même session.
_MONTHS = text(
    """
    WITH months AS (
      SELECT i, (date_trunc('month', now() AT TIME ZONE 'UTC') + make_interval(months => i))::date AS m
      FROM generate_series(0, :horizon) AS i
    ), expected AS (
      SELECT i, m,
             format('audit_event_y%sm%s', to_char(m, 'YYYY'), to_char(m, 'MM')) AS name,
             format('FOR VALUES FROM (%L) TO (%L)', (m::timestamp AT TIME ZONE 'UTC'),
                    ((m + interval '1 month')::timestamp AT TIME ZONE 'UTC')) AS bound
      FROM months
    )
    SELECT e.i, e.m, e.name,
           p.oid IS NOT NULL AS present,
           coalesce(pg_get_expr(p.relpartbound, p.oid) = e.bound, false) AS bound_ok
    FROM expected e
    LEFT JOIN LATERAL (
      SELECT c.oid, c.relpartbound FROM pg_class c JOIN pg_inherits h ON h.inhrelid = c.oid
      WHERE h.inhparent = 'public.audit_event'::regclass
        AND c.relnamespace = 'public'::regnamespace AND c.relname = e.name
    ) p ON true
    ORDER BY e.i
    """
)

_DEFAULT = text(
    "SELECT pg_relation_size(c.oid) FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid"
    " WHERE i.inhparent = 'public.audit_event'::regclass AND c.relname = 'audit_event_default'"
    " AND pg_get_expr(c.relpartbound, c.oid) = 'DEFAULT'"
)


class PartitionMaintenanceRefused(Exception):
    """Exécution refusée avant toute écriture (paramètre ou rôle)."""


def _validate_months(value: int, name: str) -> None:
    if not 1 <= value <= MAX_MONTHS_AHEAD:
        raise PartitionMaintenanceRefused(f"{name} doit être compris entre 1 et {MAX_MONTHS_AHEAD}")


def partition_names(conn: Connection) -> list[str]:
    return list(conn.execute(_PARTITIONS).scalars().all())


def ensure_partitions(conn: Connection, months_ahead: int) -> tuple[str, ...]:
    """Crée les partitions manquantes du mois courant à `months_ahead` mois après ; renvoie leurs noms.

    Ne valide pas la transaction (l'appelant décide). Échoue sans rien créer si une ligne de la partition
    par défaut tombe dans une plage à créer (PostgreSQL refuse alors la création, SQLSTATE 23514).
    """
    _validate_months(months_ahead, "--months-ahead")
    role = conn.execute(
        text(
            "SELECT r.rolsuper, r.rolbypassrls, c.relowner = r.oid AS owns"
            " FROM pg_roles r, pg_class c"
            " WHERE r.rolname = current_user AND c.oid = 'public.audit_event'::regclass"
        )
    ).one()
    if role.rolsuper or role.rolbypassrls or not role.owns:
        raise PartitionMaintenanceRefused(
            "rôle refusé : exécuter avec le propriétaire du schéma (MF_OWNER_PASSWORD, comme les migrations),"
            " jamais un super-utilisateur"
        )
    # Créer une partition verrouille la table mère : ne jamais faire attendre l'API derrière une longue
    # transaction, échouer vite et laisser la prochaine exécution réessayer.
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    conn.execute(text("SET LOCAL statement_timeout = '60s'"))
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": _LOCK_KEY})
    before = set(partition_names(conn))
    conn.execute(text("SELECT app.ensure_audit_partitions(:n)"), {"n": months_ahead})
    return tuple(sorted(set(partition_names(conn)) - before))


@dataclass(frozen=True)
class PartitionReport:
    min_months: int
    default_present: bool
    default_bytes: int
    covered_months: int  # mois consécutifs couverts APRÈS le mois courant (-1 : mois courant absent)
    covered_until: date | None  # premier jour du dernier mois couvert sans trou
    missing: tuple[str, ...]  # partitions attendues absentes ou aux bornes inattendues

    @property
    def default_empty(self) -> bool:
        return self.default_present and self.default_bytes == 0

    @property
    def ok(self) -> bool:
        return self.default_empty and not self.missing and self.covered_months >= self.min_months

    def lines(self) -> list[str]:
        out = []
        if not self.default_present:
            out.append("CRITIQUE : partition par défaut audit_event_default introuvable")
        elif self.default_empty:
            out.append("OK : partition par défaut audit_event_default vide (0 octet)")
        else:
            out.append(
                "CRITIQUE : partition par défaut audit_event_default non vide"
                f" ({self.default_bytes} octets) — au moins une écriture hors des partitions mensuelles ;"
                " appliquer la procédure de"
                " redistribution du runbook avant de créer la partition concernée"
            )
        until = f"{self.covered_until:%Y-%m}" if self.covered_until else "aucune"
        state = "OK" if not self.missing and self.covered_months >= self.min_months else "CRITIQUE"
        out.append(
            f"{state} : couverture future {max(self.covered_months, 0)} mois"
            f" (dernier mois couvert sans trou : {until}), minimum exigé {self.min_months}"
        )
        if self.missing:
            out.append(
                "CRITIQUE : partitions absentes ou aux bornes inattendues : " + ", ".join(self.missing)
            )
        return out


def check_partitions(conn: Connection, min_months: int) -> PartitionReport:
    """Lecture seule du catalogue : partition par défaut vide et couverture d'au moins `min_months` mois."""
    _validate_months(min_months, "--min-months")
    conn.execute(text("SET LOCAL TimeZone = 'UTC'"))
    rows = conn.execute(_MONTHS, {"horizon": max(_SCAN_MONTHS, min_months)}).all()
    covered = -1
    covered_until: date | None = None
    for row in rows:
        if not (row.present and row.bound_ok):
            break
        covered, covered_until = row.i, row.m
    missing = tuple(row.name for row in rows if row.i <= min_months and not (row.present and row.bound_ok))
    size = conn.execute(_DEFAULT).scalar()
    return PartitionReport(
        min_months=min_months,
        default_present=size is not None,
        default_bytes=int(size or 0),
        covered_months=covered,
        covered_until=covered_until,
        missing=missing,
    )
