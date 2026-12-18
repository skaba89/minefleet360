"""Export CSV d'un rapport périodique (FINAL99 P9-21), aux conventions de data_quality/export.py.

Format long, lisible dans un tableur : une ligne par chiffre, une ligne par cellule de tableau, précédées des
métadonnées du rapport (période, sites, date de génération, mention, limites). Séparateur « ; », BOM UTF-8,
formules neutralisées. Aucun nom ni identifiant de personne, aucun identifiant technique : les sites sont
donnés par leur code. Pas de XLSX ni de PDF serveur : aucune bibliothèque n'est dépendance du projet
(décision laissée au propriétaire, docs/REPORTS.md) ; le PDF passe par l'impression du navigateur.
"""

from datetime import UTC, datetime

from app.data_quality.export import to_csv
from app.reports.schemas import ReportOut

HEADER = [
    "Rapport",
    "Section",
    "Élément",
    "Libellé",
    "Ligne",
    "Colonne",
    "Valeur",
    "Unité",
    "Statut",
    "Période",
    "Source",
    "Définition",
    "Détail",
]


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def rows(out: ReportOut) -> list[list[object]]:
    title = out.title or ""
    meta = "Métadonnées"
    perimeter = ", ".join(f"{s.code} ({s.name})" for s in out.sites) or "aucun site"
    lines: list[list[object]] = [
        [title, meta, "PERIOD_START", "Début de période (UTC)", "", "", _iso(out.period_start)],
        [title, meta, "PERIOD_END", "Fin de période (UTC)", "", "", _iso(out.period_end)],
        [title, meta, "PERIOD_DAYS", "Durée (jours)", "", "", out.period_days],
        [title, meta, "SITES", "Sites", "", "", perimeter],
        [title, meta, "GENERATED_AT", "Date de génération (UTC)", "", "", _iso(out.generated_at)],
        [title, meta, "COMPUTED_BY", "Mention", "", "", out.computed_by],
    ]
    lines += [[title, meta, "LIMIT", "Limite", "", "", text] for text in out.limits]
    lines += [
        [title, meta, "HIDDEN_SECTION", "Section non autorisée", "", "", n] for n in out.hidden_sections
    ]
    for section in out.sections:
        for figure in section.figures:
            lines.append(
                [
                    title,
                    section.title,
                    figure.code,
                    figure.title,
                    "",
                    "",
                    figure.value,
                    figure.unit,
                    figure.status,
                    figure.period,
                    figure.source,
                    figure.definition,
                    figure.detail,
                ]
            )
        for table in section.tables:
            for index, row in enumerate(table.rows, start=1):
                for column, value in zip(table.columns, row, strict=True):
                    lines.append(
                        [
                            title,
                            section.title,
                            table.code,
                            table.title,
                            index,
                            column,
                            value,
                            "",
                            "",
                            table.period,
                            table.source,
                            table.definition,
                            "Tableau tronqué" if table.truncated else "",
                        ]
                    )
        for text in section.limits:
            lines.append([title, section.title, "LIMIT", "Limite", "", "", text])
    return lines


def to_report_csv(out: ReportOut) -> tuple[str, int]:
    lines = [line + [""] * (len(HEADER) - len(line)) for line in rows(out)]
    return to_csv(lines, HEADER), len(lines)
