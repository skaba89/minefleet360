from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

CheckCode = Literal[
    "VEHICLE_WITHOUT_METER_READING",
    "VEHICLE_METER_READING_STALE",
    "VEHICLE_WITHOUT_RATED_PAYLOAD",
    "WEIGHING_ENTERED_MANUALLY",
    "GPS_CLOCK_SUSPECT",
    "PHYSICAL_SENSOR_WITHOUT_WHEEL",
    # Contrôles croisés entre domaines (FINAL99 P9-08).
    "ROTATION_COMPLETED_WITHOUT_WEIGHING",
    "MISSION_COMPLETED_WITHOUT_ROTATION",
    "FUEL_ISSUED_TO_OUT_OF_SERVICE_VEHICLE",
    "GPS_WITHOUT_ASSIGNMENT",
    "GPS_TRACKER_REJECTIONS",
]
Domain = Literal["FLEET", "DISPATCH", "GPS", "IOT", "FUEL"]
ParameterOrigin = Literal["VALEUR_DE_TRAVAIL", "SOCIETE"]


class QualityAppliedParameter(BaseModel):
    """Paramètre appliqué par un contrôle. VALEUR_DE_TRAVAIL : défaut du code, non validé (exploitant)."""

    code: str
    value: float
    unit: str
    origin: ParameterOrigin


class QualityExample(BaseModel):
    entity_id: UUID
    reference: str
    site_id: UUID


class QualityCheck(BaseModel):
    code: CheckCode
    domain: Domain
    # True : seules les lignes de la période sont examinées ; False : état actuel du référentiel.
    period_bound: bool
    examined: int
    # Rien à examiner n'est pas un résultat conforme : l'état le dit explicitement.
    status: Literal["NO_DATA", "CLEAR", "TO_REVIEW"]
    to_review: int
    examples: list[QualityExample]
    parameters: list[QualityAppliedParameter]


class QualityReport(BaseModel):
    generated_at: AwareDatetime
    period_start: AwareDatetime
    period_days: int
    checks: list[QualityCheck]
    # Contrôles non exécutés faute de droit de lecture sur le module : jamais présentés comme conformes.
    not_authorized: list[CheckCode]


class QualitySummary(BaseModel):
    generated_at: AwareDatetime
    # AI : reformulé par un modèle à partir des seuls totaux ; RULES : texte calculé, sans modèle.
    source: Literal["RULES", "AI"]
    text: str
    model: str | None = None
    # Raison du texte calculé ; absente quand le modèle a répondu.
    fallback: (
        Literal["DISABLED", "BUSY", "REFUSED", "UNAVAILABLE", "INVALID_RESPONSE", "UNFAITHFUL"] | None
    ) = None


# --- Historique (FINAL99 P7, lot 08) -------------------------------------------------------------------

# Rien à examiner donne DONNEES_INSUFFISANTES, jamais CONFORME ; aucun score n'est calculé.
HistoryState = Literal[
    "CONFORME", "NON_CONFORME", "NON_EVALUE", "NON_AUTORISE", "DONNEES_INSUFFISANTES", "INDISPONIBLE"
]
RunOutcome = Literal["COMPLETE", "PARTIAL", "FAILED"]
TrendDirection = Literal["HAUSSE", "BAISSE", "STABLE", "INDETERMINE"]


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Absent : toute la société, réservé à une portée société.
    site_id: UUID | None = None
    period_days: int = Field(default=30, ge=1, le=90)


class HistoryResult(BaseModel):
    code: CheckCode
    version: int
    domain: Domain
    period_bound: bool
    # Tables lues par le contrôle.
    data_source: str
    state: HistoryState
    examined: int | None
    anomalies: int | None
    error_code: Literal["QUERY_FAILED", "TIMEOUT"] | None
    # Vrai : le lecteur n'a pas le droit de lecture du module sur ce périmètre ; compteurs retirés.
    masked: bool
    # Paramètres appliqués par l'exécution (vide avant P9-08 ou pour un contrôle sans paramètre).
    parameters: list[QualityAppliedParameter]


class RunOut(BaseModel):
    run_id: UUID
    site_id: UUID | None
    period_days: int
    period_start: AwareDatetime
    period_end: AwareDatetime
    trigger_source: Literal["API"]
    outcome: RunOutcome
    started_at: AwareDatetime
    finished_at: AwareDatetime
    results: list[HistoryResult]


class HistoryRow(HistoryResult):
    run_id: UUID
    site_id: UUID | None
    period_days: int
    period_start: AwareDatetime
    # Date d'exécution : fin de la période examinée.
    executed_at: AwareDatetime
    outcome: RunOutcome


class PeriodBounds(BaseModel):
    start: AwareDatetime
    end: AwareDatetime


class PeriodSide(BaseModel):
    runs: int
    states: dict[HistoryState, int]
    last: HistoryRow | None


class CompareItem(BaseModel):
    code: CheckCode
    masked: bool
    a: PeriodSide
    b: PeriodSide
    # Écart d'anomalies entre les derniers résultats mesurés (B - A) ; absent sans mesure des deux côtés.
    anomalies_change: int | None


class CompareOut(BaseModel):
    site_id: UUID | None
    a: PeriodBounds
    b: PeriodBounds
    items: list[CompareItem]


class TrendPoint(BaseModel):
    run_id: UUID
    executed_at: AwareDatetime
    state: HistoryState
    examined: int | None
    anomalies: int | None


class TrendItem(BaseModel):
    code: CheckCode
    masked: bool
    # Les plus récents, dans l'ordre chronologique, bornés.
    points: list[TrendPoint]
    measured_points: int
    direction: TrendDirection


class TrendOut(BaseModel):
    site_id: UUID | None
    start: AwareDatetime
    end: AwareDatetime
    max_points: int
    items: list[TrendItem]


# --- Seuils et anomalies suivies (FINAL99 P9-08) -------------------------------------------------------


class QualityThresholdOut(BaseModel):
    check_code: CheckCode
    parameter_code: str
    label: str
    unit: str
    value: float
    default_value: float
    minimum: float
    maximum: float
    # VALEUR_DE_TRAVAIL : défaut du code, non validé ; SOCIETE : réglé par la société.
    origin: ParameterOrigin
    set_at: AwareDatetime | None
    reason: str | None


class QualityThresholdList(BaseModel):
    items: list[QualityThresholdOut]


class QualityThresholdSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_code: CheckCode
    parameter_code: str = Field(min_length=2, max_length=63)
    # Absent : retour à la valeur de travail.
    value: float | None
    reason: str = Field(min_length=10, max_length=500)


AnomalyStatus = Literal["OPEN", "IN_PROGRESS", "RESOLVED", "IGNORED"]
AnomalyEventType = Literal["DETECTED", "ASSIGNED", "STARTED", "RESOLVED", "IGNORED"]
AnomalyAction = Literal["START", "RESOLVE", "IGNORE"]


class QualityAnomalyScan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site_id: UUID
    period_days: int = Field(default=30, ge=1, le=90)


class QualityScanItem(BaseModel):
    code: CheckCode
    # NON_AUTORISE : l'auteur ne lit pas le module sur ce site ; INDISPONIBLE : requête en échec ou trop
    # longue. Dans les deux cas rien n'est ouvert.
    state: Literal["SCANNED", "NON_AUTORISE", "INDISPONIBLE"]
    to_review: int | None
    opened: int
    already_tracked: int
    # Vrai : plus de lignes à revoir que la borne d'ouverture par contrôle et par passage.
    truncated: bool


class QualityScanOut(BaseModel):
    site_id: UUID
    period_start: AwareDatetime
    period_end: AwareDatetime
    max_per_check: int
    items: list[QualityScanItem]


class QualityAnomalyLineage(BaseModel):
    """D'où vient l'anomalie : règle, version, tables lues, paramètres et période examinée, figés."""

    check_code: CheckCode
    check_version: int
    domain: Domain
    rule: str
    data_source: str
    parameters: list[QualityAppliedParameter]
    period_start: AwareDatetime
    period_end: AwareDatetime


class QualityAnomalyPerson(BaseModel):
    user_account_id: UUID
    display_name: str | None


class QualityAnomalyOut(BaseModel):
    anomaly_id: UUID
    site_id: UUID
    entity_id: UUID
    reference: str
    status: AnomalyStatus
    assignee: QualityAnomalyPerson | None
    # Nombre d'événements : à renvoyer comme `version` pour la transition suivante.
    version: int
    detected_at: AwareDatetime
    updated_at: AwareDatetime
    lineage: QualityAnomalyLineage


class QualityAnomalyEventOut(BaseModel):
    seq: int
    event_type: AnomalyEventType
    status: AnomalyStatus
    assignee: QualityAnomalyPerson | None
    comment: str | None
    actor: QualityAnomalyPerson
    occurred_at: AwareDatetime


class QualityAnomalyDetail(QualityAnomalyOut):
    events: list[QualityAnomalyEventOut]


class QualityAnomalyTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: AnomalyAction
    version: int = Field(ge=1)
    # Obligatoire (10 caractères au moins) pour IGNORE.
    comment: str | None = Field(default=None, max_length=2000)


class QualityAnomalyAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignee_user_id: UUID
    version: int = Field(ge=1)
    comment: str | None = Field(default=None, max_length=2000)


class QualityAnomalyAssignees(BaseModel):
    items: list[QualityAnomalyPerson]
