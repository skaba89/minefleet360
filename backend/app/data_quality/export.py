"""Export CSV de l'historique de qualité (FINAL99 P7, lot 09), aux conventions de frontend/src/lib/csv.ts.

Séparateur « ; », BOM UTF-8 pour Excel en français, cellules entre guillemets. Une valeur qui commence par un
caractère interprétable comme formule (=, +, -, @, tabulation, retour chariot, après d'éventuels blancs) est
préfixée d'une apostrophe, sauf un nombre. Aucune personne, aucun exemple, aucun secret : seulement des
totaux, des codes et les codes de site. L'export est borné et journalisé.
"""

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.data_quality import anomalies, history
from app.data_quality.schemas import AnomalyStatus, CheckCode, HistoryRow, QualityAnomalyOut
from app.data_quality.summary import LABELS

MAX_ROWS = 5000
_FORMULA = re.compile(r"^\s*[=+@\t\r-]")
_NUMBER = re.compile(r"^-?\d+([.,]\d+)?$")

HEADER = [
    "Exécution",
    "Date d'exécution (UTC)",
    "Début de période (UTC)",
    "Fin de période (UTC)",
    "Jours",
    "Périmètre",
    "Contrôle",
    "Libellé",
    "Version",
    "Domaine",
    "Résultat",
    "Données examinées",
    "Anomalies",
    "Erreur",
    "Provenance",
    "Issue de l'exécution",
    "Limites",
]

LIMITS: dict[str, str] = {
    "CONFORME": "Aucune anomalie sur les données examinées ; totaux seulement, sans exemple.",
    "NON_CONFORME": "Constat à vérifier, pas une faute ; totaux seulement, sans exemple.",
    "DONNEES_INSUFFISANTES": "Aucune donnée à examiner : aucune conclusion possible.",
    "NON_AUTORISE": "Non mesuré : droit de lecture du module absent sur ce périmètre.",
    "NON_EVALUE": "Non mesuré : temps d'exécution épuisé avant ce contrôle.",
    "INDISPONIBLE": "Non mesuré : la requête du contrôle a échoué.",
}
MASKED = "Masqué : votre rôle ne lit pas le module de ce contrôle sur ce périmètre."


def cell(value: object) -> str:
    if value is None:
        return '""'
    raw = ("oui" if value else "non") if isinstance(value, bool) else str(value)
    if _FORMULA.match(raw) and not _NUMBER.match(raw.strip()):
        raw = "'" + raw
    return '"' + raw.replace('"', '""') + '"'


def to_csv(rows: list[list[object]], header: list[str] | None = None) -> str:
    lines: list[list[object]] = [list(header or HEADER), *rows]
    return "\ufeff" + "".join(";".join(cell(v) for v in line) + "\r\n" for line in lines)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _site_codes(auth: Authorized, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = auth.db.execute(
        text("SELECT site_id, code FROM site WHERE tenant_id = :tenant AND site_id = ANY(:ids)").bindparams(
            bindparam("ids", type_=ARRAY(PG_UUID(as_uuid=True)))
        ),
        {"tenant": auth.tenant_id, "ids": sorted(ids)},
    ).all()
    return {row.site_id: row.code for row in rows}


def _line(row: HistoryRow, sites: dict[uuid.UUID, str]) -> list[object]:
    perimeter = "Société entière" if row.site_id is None else f"Site {sites.get(row.site_id, row.site_id)}"
    return [
        row.run_id,
        _iso(row.executed_at),
        _iso(row.period_start),
        _iso(row.executed_at),
        row.period_days,
        perimeter,
        row.code,
        LABELS[row.code],
        row.version,
        row.domain,
        row.state,
        row.examined,
        row.anomalies,
        row.error_code,
        f"{row.data_source} ; exécution via l'API",
        row.outcome,
        MASKED if row.masked else LIMITS[row.state],
    ]


def export(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    executed_from: datetime | None,
    executed_to: datetime | None,
) -> tuple[str, int, bool]:
    rows, total = history.history_rows(
        auth,
        site_id=site_id,
        check_code=check_code,
        executed_from=executed_from,
        executed_to=executed_to,
        limit=MAX_ROWS,
        offset=0,
    )
    truncated = total > len(rows)
    sites = _site_codes(auth, {row.site_id for row in rows if row.site_id is not None})
    filters: dict[str, Any] = {
        "site_id": site_id,
        "check_code": check_code,
        "executed_from": executed_from.isoformat() if executed_from else None,
        "executed_to": executed_to.isoformat() if executed_to else None,
    }
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="data_quality.history.export",
        entity_type="data_quality_history",
        site_id=site_id,
        after={"rows": len(rows), "total": total, "truncated": truncated, "format": "csv", **filters},
    )
    return to_csv([_line(row, sites) for row in rows]), len(rows), truncated


# --- Anomalies suivies (FINAL99 P9-08) ----------------------------------------------------------------
# Pas de XLSX : aucune bibliothèque de tableur n'est dépendance du projet (décision « dépendance XLSX »
# laissée
# au propriétaire, docs/DATA_QUALITY.md). Ni nom ni compte : « Affectée » dit seulement oui ou non.

ANOMALY_HEADER = [
    "Anomalie",
    "Périmètre",
    "Contrôle",
    "Libellé",
    "Version de règle",
    "Domaine",
    "Référence",
    "Donnée concernée",
    "État",
    "Affectée",
    "Détectée le (UTC)",
    "Dernier changement (UTC)",
    "Début de période examinée (UTC)",
    "Fin de période examinée (UTC)",
    "Tables lues",
    "Paramètres appliqués",
]


ORIGIN = {"VALEUR_DE_TRAVAIL": "valeur de travail", "SOCIETE": "société"}


def _parameters(row: QualityAnomalyOut) -> str:
    return " ; ".join(f"{p.code} = {p.value:g} {p.unit} ({ORIGIN[p.origin]})" for p in row.lineage.parameters)


def _anomaly_line(row: QualityAnomalyOut, sites: dict[uuid.UUID, str]) -> list[object]:
    return [
        row.anomaly_id,
        f"Site {sites.get(row.site_id, row.site_id)}",
        row.lineage.check_code,
        LABELS[row.lineage.check_code],
        row.lineage.check_version,
        row.lineage.domain,
        row.reference,
        row.entity_id,
        row.status,
        row.assignee is not None,
        _iso(row.detected_at),
        _iso(row.updated_at),
        _iso(row.lineage.period_start),
        _iso(row.lineage.period_end),
        row.lineage.data_source,
        _parameters(row),
    ]


def export_anomalies(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    statuses: list[AnomalyStatus] | None,
) -> tuple[str, int, bool]:
    rows, total = anomalies.anomaly_rows(
        auth, site_id=site_id, check_code=check_code, statuses=statuses, mine=False, limit=MAX_ROWS, offset=0
    )
    truncated = total > len(rows)
    sites = _site_codes(auth, {row.site_id for row in rows})
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="data_quality.anomaly.export",
        entity_type="data_quality_anomaly",
        site_id=site_id,
        after={
            "rows": len(rows),
            "total": total,
            "truncated": truncated,
            "format": "csv",
            "site_id": str(site_id) if site_id else None,
            "check_code": check_code,
            "statuses": statuses,
        },
    )
    return to_csv([_anomaly_line(row, sites) for row in rows], ANOMALY_HEADER), len(rows), truncated
