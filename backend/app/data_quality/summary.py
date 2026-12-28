"""Synthèse du rapport de qualité (P06-D). Le texte calculé fait foi ; le modèle ne fait que reformuler.

Seuls des libellés fixes et des totaux partent vers la passerelle : ni société, ni site, ni engin.
Le modèle ne reçoit que les écarts chiffrés : à l'essai réel du 28-12-2026, il changeait « aucune donnée sur
les capteurs sans roue » en « des capteurs n'ont pas de roue », ce que le contrôle des nombres ne voit pas.
Ce qui est sans écart ou non contrôlé est donc ajouté mot pour mot par l'application.
"""

import logging
import re

from app.core.ai_gateway import GatewayUnavailable, complete
from app.core.config import Settings
from app.data_quality.schemas import CheckCode, QualityReport, QualitySummary

LABELS: dict[CheckCode, str] = {
    "VEHICLE_WITHOUT_METER_READING": "engins sans aucun relevé de compteur",
    "VEHICLE_METER_READING_STALE": "engins déjà relevés mais sans nouveau relevé sur la période",
    "VEHICLE_WITHOUT_RATED_PAYLOAD": "engins sans charge utile renseignée",
    "WEIGHING_ENTERED_MANUALLY": "pesées saisies à la main",
    "GPS_CLOCK_SUSPECT": "engins dont l'horloge GPS est suspecte",
    "PHYSICAL_SENSOR_WITHOUT_WHEEL": "capteurs physiques sans roue associée",
    "ROTATION_COMPLETED_WITHOUT_WEIGHING": "rotations terminées sans pesée valide",
    "MISSION_COMPLETED_WITHOUT_ROTATION": "missions terminées sans rotation terminée",
    "FUEL_ISSUED_TO_OUT_OF_SERVICE_VEHICLE": "sorties de carburant pour un engin hors service",
    "GPS_WITHOUT_ASSIGNMENT": "engins avec des positions GPS hors affectation",
    "GPS_TRACKER_REJECTIONS": "traceurs GPS aux refus répétés",
}

# Même flux que le connecteur : l'écart d'un texte se compte avec les autres issues (P11-04).
log = logging.getLogger("app.ai_gateway")


def _findings(report: QualityReport) -> list[str]:
    """Écarts chiffrés, les plus fréquents d'abord : la seule partie que le modèle reformule."""
    found = sorted(
        (c for c in report.checks if c.status == "TO_REVIEW"),
        key=lambda c: c.to_review / c.examined,
        reverse=True,
    )
    return [f"{LABELS[c.code]} : {c.to_review} à revoir sur {c.examined}" for c in found]


def _remarks(report: QualityReport) -> list[str]:
    """Sans écart, sans donnée ou non autorisé : jamais confié au modèle."""
    clear = [LABELS[c.code] for c in report.checks if c.status == "CLEAR"]
    no_data = [LABELS[c.code] for c in report.checks if c.status == "NO_DATA"]
    lines = []
    if clear:
        lines.append(f"aucun écart constaté : {', '.join(clear)}")
    if no_data:
        lines.append(f"aucune donnée, sans conclusion possible : {', '.join(no_data)}")
    if report.not_authorized:
        names = ", ".join(LABELS[code] for code in report.not_authorized)
        lines.append(f"contrôles non exécutés faute de droit : {names}")
    return lines


def facts(report: QualityReport) -> list[str]:
    """Constats exacts, les plus fréquents d'abord ; ce qui n'a pas pu être contrôlé est toujours dit."""
    return _findings(report) + _remarks(report)


def _sentences(lines: list[str]) -> str:
    return " ".join(f"{line[0].upper()}{line[1:]}." for line in lines)


def _prompt(report: QualityReport, lines: list[str]) -> str:
    return (
        "Tu rédiges en français une synthèse de 50 mots au plus, en phrases simples, pour un responsable de "
        "flotte minière. Utilise uniquement les constats ci-dessous. N'ajoute aucun chiffre, aucune cause, "
        "aucun pourcentage et aucune recommandation. "
        "Chaque ligne est un contrôle distinct.\n"
        f"Période : {report.period_days} derniers jours.\nConstats :\n"
        + "\n".join(f"- {line}" for line in lines)
    )


def _numbers(text: str) -> set[int]:
    joined = re.sub(r"(?<=\d)[\s.,  ](?=\d{3}(?!\d))", "", text)
    return {int(n) for n in re.findall(r"[0-9]+", joined)}


def is_faithful(text: str, prompt_facts: str) -> bool:
    """Refuse un texte coupé ou un nombre absent des constats ; ne vérifie pas le sens des phrases."""
    return text.endswith((".", "!", "»")) and _numbers(text) <= _numbers(prompt_facts)


def summarize(report: QualityReport, settings: Settings) -> QualitySummary:
    lines = _findings(report)
    computed = _sentences(facts(report))
    if not lines:  # rien à reformuler : aucun appel
        return QualitySummary(generated_at=report.generated_at, source="RULES", text=computed)
    try:
        answer = complete(settings, _prompt(report, lines))
    except GatewayUnavailable as exc:
        return QualitySummary(
            generated_at=report.generated_at, source="RULES", text=computed, fallback=exc.reason
        )
    if not is_faithful(answer.text, f"{report.period_days} " + "\n".join(lines)):
        # Le texte écarté n'est pas journalisé (la passerelle ne le garde pas non plus) : l'identifiant relie
        # l'écart à sa ligne d'audit côté passerelle (statut, durée).
        log.warning(
            "ai_gateway outcome=UNFAITHFUL gateway_request_id=%s",
            answer.request_id,
            extra={
                "ai_event": "rejected",
                "ai_outcome": "UNFAITHFUL",
                "gateway_request_id": answer.request_id,
            },
        )
        return QualitySummary(
            generated_at=report.generated_at, source="RULES", text=computed, fallback="UNFAITHFUL"
        )
    text = " ".join(filter(None, [answer.text, _sentences(_remarks(report))]))
    return QualitySummary(generated_at=report.generated_at, source="AI", text=text, model=answer.model)
