"""Copilote MineFleet (FINAL99 P11-05) : contrat de lecture, docs/AI_COPILOT.md.

Une question est un identifiant d'un registre fermé, jamais un texte libre. La réponse reprend le format des
rapports (sections, chiffres, tableaux, sources, éléments masqués) et y ajoute une explication et des
recommandations tirées de gabarits fixes, puis l'état de la passerelle IA.
"""

import uuid
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from app.reports.schemas import ReportSection, ReportSite

QuestionCode = Literal[
    "COSTLIEST_VEHICLES",
    "MOST_PRODUCTIVE_SITE",
    "ABNORMAL_FUEL_CONSUMPTION",
    "EQUIPMENT_NEEDING_INTERVENTION",
    "ROTATION_SLOWDOWN",
    "HSE_FOLLOW_UP",
    "DATA_INCONSISTENCIES",
    "LOSS_MAKING_CONTRACTS",
]
# ANSWERED : au moins une section lue ; NOT_AUTHORIZED : aucune section lisible sur ce périmètre (titres des
# sections masquées seulement, comme les rapports) ; METHOD_NOT_VALIDATED : la question exige une méthode non
# approuvée, aucun chiffre n'est produit.
AnswerStatus = Literal["ANSWERED", "NOT_AUTHORIZED", "METHOD_NOT_VALIDATED"]
# DISABLED : passerelle coupée (MF_AI_GATEWAY_ENABLED=false) ; NOT_REQUESTED : passerelle active, explication
# IA non demandée ; UNFAITHFUL : texte écarté par le contrôle de fidélité ; autres : raisons du connecteur.
AiReason = Literal[
    "DISABLED", "NOT_REQUESTED", "BUSY", "REFUSED", "UNAVAILABLE", "INVALID_RESPONSE", "UNFAITHFUL"
]

COMPUTED_BY = (
    "Réponse calculée par l'application à partir des écrans d'origine : chiffres des services existants, "
    "explication et recommandations issues de gabarits fixes. Aucune IA."
)


class CopilotRecommendation(BaseModel):
    code: str
    text: str
    # Écran où l'action se fait ; rien n'est déclenché par le copilote.
    link: str
    # Règle ou document existant dont découle la recommandation.
    basis: str


class CopilotAi(BaseModel):
    available: bool
    reason: AiReason | None
    # Reformulation des constats par le modèle, seulement si la passerelle a répondu et que le texte a passé
    # le contrôle de fidélité ; l'explication calculée fait toujours foi.
    text: str | None = None
    model: str | None = None


class CopilotAnswer(BaseModel):
    question: QuestionCode
    title: str
    status: AnswerStatus
    site_id: uuid.UUID | None
    # Site choisi, ou sites couverts par `supervision.copilot.ask` ; chaque section n'utilise que les sites
    # que la permission de son module couvre.
    sites: list[ReportSite]
    period_days: int
    period_start: AwareDatetime
    period_end: AwareDatetime
    generated_at: AwareDatetime
    computed_by: str
    sections: list[ReportSection]
    # Éléments et sections retirés faute de droit (même format que les rapports, titres seulement).
    hidden_items: int
    hidden_sections: list[str]
    # Explication déterministe : phrases construites par gabarit à partir des seules valeurs des sections.
    explanation: list[str]
    recommendations: list[CopilotRecommendation]
    limits: list[str]
    ai: CopilotAi


class CopilotQuestionPart(BaseModel):
    title: str
    permissions: list[str]
    route: str


class CopilotQuestion(BaseModel):
    code: QuestionCode
    title: str
    description: str
    parts: list[CopilotQuestionPart]
    # Vrai si au moins une section est lisible sur au moins un site du compte.
    readable: bool


class CopilotCatalog(BaseModel):
    questions: list[CopilotQuestion]
    ai: CopilotAi
    computed_by: str


# --- Centre de pilotage IA (FINAL99 P12-08), lecture seule ---------------------------------------------

# ACTIVE : passerelle activée et dernier échange de ce processus réussi ; DISABLED : passerelle coupée ;
# BUSY : pause demandée par la passerelle, appel en cours ou dernier appel saturé ; UNAVAILABLE :
# coupe-circuit ouvert ou dernier appel en échec ; BLOCKED : dernier appel refusé (clé, portée) ;
# NOT_QUALIFIED : rien ne prouve que la fonctionnalité marche (aucun échange constaté, ou fonctionnalité
# non développée).
AiFeatureStatus = Literal["ACTIVE", "DISABLED", "BUSY", "UNAVAILABLE", "BLOCKED", "NOT_QUALIFIED"]
AiFeatureCode = Literal["QUALITY_SUMMARY", "COPILOT_EXPLANATION", "COPILOT_FREE_TEXT"]
AiOutcome = Literal["OK", "BUSY", "REFUSED", "UNAVAILABLE", "INVALID_RESPONSE"]


class AiGatewayStatus(BaseModel):
    status: AiFeatureStatus
    reason: str
    enabled: bool
    # Adresse et clé renseignées (valeurs jamais renvoyées).
    configured: bool
    breaker_open: bool
    breaker_open_remaining_s: int
    paused_reason: Literal["BUSY", "UNAVAILABLE"] | None
    paused_remaining_s: int
    call_in_progress: bool
    last_outcome: AiOutcome | None
    # Aucune qualification n'est consignée (docs/AI_GATEWAY.md, P11-04) : toujours faux tant qu'elle ne
    # l'est pas.
    qualified: bool


class AiFeature(BaseModel):
    code: AiFeatureCode
    title: str
    description: str
    status: AiFeatureStatus
    reason: str
    # Ce que l'écran affiche sans IA (le texte calculé fait toujours foi).
    fallback: str
    permission: str
    route: str | None
    link: str | None


class AiMeasure(BaseModel):
    code: str
    title: str
    # None et measured=false : aucun compteur n'existe dans l'application (jamais un zéro inventé).
    value: int | None
    measured: bool
    source: str
    scope: str


class AiStatusOut(BaseModel):
    generated_at: AwareDatetime
    gateway: AiGatewayStatus
    features: list[AiFeature]
    measures: list[AiMeasure]
    limits: list[str]
