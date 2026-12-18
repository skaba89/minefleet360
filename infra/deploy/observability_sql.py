"""Lecture du relevé d'observabilité (P9-28, P11-23), partagée par le collecteur et ses tests.

Depuis P11-23, le relevé est calculé par la fonction ``monitor.snapshot()`` (migration 0118) : SECURITY
DEFINER, ``search_path`` fixé, lecture seule, EXECUTE accordé au seul rôle ``mf_monitor``. Ce rôle n'a aucun
droit sur les tables (ni super-utilisateur ni BYPASSRLS) : il ne peut obtenir que les agrégats de la fonction.
Le collecteur n'a plus besoin du super-utilisateur.

Le relevé ne contient que des agrégats : code de société, horodatages UTC des derniers événements, statut des
derniers passages de normalisation, couverture des partitions d'audit. Jamais une position, un identifiant
d'engin ou de personne, ni un message d'erreur. Bibliothèque standard uniquement (exécuté hors image API).
"""

from __future__ import annotations

SCHEMA_VERSION = 1
FEATURE_KEYS = ("ingestion_journal", "normalization_watermark", "audit_partitioned")
# Rôle de supervision créé hors Alembic (infra/db/init/00_bootstrap.sh, infra/db/monitor-role.sql).
MONITOR_ROLE = "mf_monitor"
# Horizon d'examen des partitions d'audit (mois après le mois courant), aligné sur MAX_MONTHS_AHEAD (36) ;
# même valeur que la constante `scan` de monitor.snapshot().
AUDIT_SCAN_MONTHS = 36

SNAPSHOT_QUERY = "SELECT monitor.snapshot()"


def parse_features(raw: object) -> dict[str, bool]:
    """Valide l'objet `features` du relevé (objet JSON de booléens, clés connues uniquement)."""
    if not isinstance(raw, dict) or set(raw) != set(FEATURE_KEYS):
        raise ValueError("réponse de détection inattendue")
    if not all(isinstance(raw[key], bool) for key in FEATURE_KEYS):
        raise ValueError("réponse de détection inattendue")
    return {key: bool(raw[key]) for key in FEATURE_KEYS}


def read_only_script(query: str) -> str:
    """Script psql : transaction READ ONLY bornée, annulée en fin de lecture, une seule ligne en sortie."""
    return "\n".join(
        (
            "\\set ON_ERROR_STOP 1",
            "BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;",
            "SET LOCAL statement_timeout = '20s';",
            "SET LOCAL lock_timeout = '2s';",
            "SET LOCAL idle_in_transaction_session_timeout = '30s';",
            "SET LOCAL TimeZone = 'UTC';",
            f"{query};",
            "ROLLBACK;",
            "",
        )
    )
