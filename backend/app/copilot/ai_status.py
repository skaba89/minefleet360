"""Centre de pilotage IA (FINAL99 P12-08) : état RÉEL de la passerelle et des fonctionnalités IA, en lecture.

Tout vient de `app.core.ai_gateway.state` (réglages et coupe-circuit de ce processus) : aucun appel réseau,
aucune donnée de société, ni adresse ni clé. Rien n'est présenté comme opérationnel sans preuve : une
passerelle activée qui n'a encore réussi aucun échange dans ce processus est NOT_QUALIFIED, jamais ACTIVE.
Les compteurs absents de l'application sont rendus « non mesurés » (docs/AI_GATEWAY.md, section P12-08).
"""

from app.authz.dependencies import Authorized
from app.copilot.schemas import AiFeature, AiFeatureStatus, AiGatewayStatus, AiMeasure, AiStatusOut
from app.core import ai_gateway
from app.core.config import Settings

LOG_SOURCE = "Journal structuré app.ai_gateway (une ligne par tentative), docs/AI_GATEWAY.md P11-04"
PROCESS_SCOPE = "Processus de l'API qui a servi cette lecture (un état par processus, MF_API_WORKERS)"

LIMITS = (
    "Lecture seule : aucune activation, aucun appel à la passerelle, aucun réglage depuis cet écran.",
    "État propre au processus de l'API qui répond : avec plusieurs processus, deux lectures peuvent "
    "différer.",
    "État commun à toutes les sociétés (passerelle partagée) : aucune donnée de société n'y figure.",
    "Qualification de la passerelle non consignée (docs/AI_GATEWAY.md, P11-04) : aucun résultat de modèle "
    "n'est garanti, l'explication calculée fait toujours foi.",
    "Compteurs d'appels, latences et jetons : non mesurés par l'application (journal structuré et /metrics "
    "de la passerelle seulement).",
)


def gateway_status(state: ai_gateway.GatewayState) -> tuple[AiFeatureStatus, str]:
    """Statut dérivé de l'état réel, dans l'ordre de ce qui empêche un appel de partir ou d'aboutir."""
    b = state.breaker
    if not state.enabled:
        return "DISABLED", (
            "Passerelle coupée (MF_AI_GATEWAY_ENABLED=false) : aucun appel ne part, les écrans rendent le "
            "texte calculé par l'application."
        )
    if b.open_remaining_s > 0:
        return "UNAVAILABLE", (
            f"Coupe-circuit ouvert après {b.consecutive_failures} échec(s) consécutif(s) : aucun appel "
            f"pendant encore {b.open_remaining_s} s."
        )
    if b.paused_reason is not None:
        status: AiFeatureStatus = "BUSY" if b.paused_reason == "BUSY" else "UNAVAILABLE"
        return status, f"Pause demandée par la passerelle (Retry-After) : encore {b.paused_remaining_s} s."
    if state.call_in_progress:
        return "BUSY", (
            "Un appel est en cours dans ce processus (un seul à la fois) : les suivants rendent le texte "
            "calculé."
        )
    if b.last_outcome is None:
        return "NOT_QUALIFIED", (
            "Passerelle activée, mais aucun échange constaté par ce processus depuis son démarrage : rien ne "
            "prouve qu'elle répond."
        )
    if b.last_outcome == "OK":
        return "ACTIVE", "Passerelle activée ; le dernier échange de ce processus a abouti."
    if b.last_outcome == "REFUSED":
        return "BLOCKED", (
            "Dernier appel refusé par la passerelle (clé, portée ou demande) : intervention de l'exploitant "
            "requise."
        )
    if b.last_outcome == "BUSY":
        return "BUSY", "Dernier appel refusé pour saturation ou quota (429) : texte calculé en attendant."
    return "UNAVAILABLE", f"Dernier appel en échec ({b.last_outcome}) : texte calculé en attendant."


def _features(status: AiFeatureStatus, reason: str) -> list[AiFeature]:
    return [
        AiFeature(
            code="QUALITY_SUMMARY",
            title="Synthèse rédigée de la qualité des données",
            description=(
                "Reformulation des constats du rapport de qualité (libellés fixes et totaux seulement)."
            ),
            status=status,
            reason=reason,
            fallback="Texte calculé par l'application, sans intelligence artificielle.",
            permission="supervision.quality.read",
            route="GET /data-quality/summary",
            link="/qualite-donnees",
        ),
        AiFeature(
            code="COPILOT_EXPLANATION",
            title="Reformulation des réponses du copilote",
            description="Reformulation facultative des constats d'une question du registre (with_ai=true).",
            status=status,
            reason=reason,
            fallback=(
                "Explication déterministe issue de gabarits fixes (calcul déterministe — IA non activée)."
            ),
            permission="supervision.copilot.ask",
            route="GET /copilot/ask?with_ai=true",
            link="/copilote",
        ),
        AiFeature(
            code="COPILOT_FREE_TEXT",
            title="Question en texte libre au copilote",
            description="Interprétation d'une question libre vers un identifiant du registre.",
            status="NOT_QUALIFIED",
            reason=(
                "Non développée : exige une passerelle qualifiée et des tests d'injection propres "
                "(docs/AI_COPILOT.md, section 6). Aucune saisie libre n'est proposée."
            ),
            fallback="Choix d'une question dans le registre fermé.",
            permission="supervision.copilot.ask",
            route=None,
            link=None,
        ),
    ]


def _measures(state: ai_gateway.GatewayState) -> list[AiMeasure]:
    def not_measured(code: str, title: str, source: str) -> AiMeasure:
        return AiMeasure(code=code, title=title, value=None, measured=False, source=source, scope="—")

    return [
        AiMeasure(
            code="CONSECUTIVE_FAILURES",
            title="Échecs consécutifs (coupe-circuit)",
            value=state.breaker.consecutive_failures,
            measured=True,
            source="Coupe-circuit du connecteur (app/core/ai_gateway.py)",
            scope=PROCESS_SCOPE,
        ),
        not_measured("CALLS", "Nombre d'appels", LOG_SOURCE),
        not_measured("LATENCY", "Durée des appels", LOG_SOURCE),
        not_measured("REJECTED_TEXTS", "Textes écartés (contrôle de fidélité)", LOG_SOURCE),
        not_measured(
            "TOKENS", "Jetons consommés", "/metrics de la passerelle (clé metrics:read), non raccordé"
        ),
    ]


def read_status(auth: Authorized, settings: Settings) -> AiStatusOut:
    state = ai_gateway.state(settings)
    status, reason = gateway_status(state)
    b = state.breaker
    return AiStatusOut(
        generated_at=auth.clock.now(),
        gateway=AiGatewayStatus(
            status=status,
            reason=reason,
            enabled=state.enabled,
            configured=state.configured,
            breaker_open=b.open_remaining_s > 0,
            breaker_open_remaining_s=b.open_remaining_s,
            paused_reason=None
            if b.paused_reason is None
            else ("BUSY" if b.paused_reason == "BUSY" else "UNAVAILABLE"),
            paused_remaining_s=b.paused_remaining_s,
            call_in_progress=state.call_in_progress,
            last_outcome=b.last_outcome,
            qualified=False,
        ),
        features=_features(status, reason),
        measures=_measures(state),
        limits=list(LIMITS),
    )
