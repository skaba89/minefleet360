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
]


class QualityExample(BaseModel):
    entity_id: UUID
    reference: str
    site_id: UUID


class QualityCheck(BaseModel):
    code: CheckCode
    domain: Literal["FLEET", "DISPATCH", "GPS", "IOT"]
    # True : seules les lignes de la période sont examinées ; False : état actuel du référentiel.
    period_bound: bool
    examined: int
    # Rien à examiner n'est pas un résultat conforme : l'état le dit explicitement.
    status: Literal["NO_DATA", "CLEAR", "TO_REVIEW"]
    to_review: int
    examples: list[QualityExample]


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
    domain: Literal["FLEET", "DISPATCH", "GPS", "IOT"]
    period_bound: bool
    # Tables lues par le contrôle.
    data_source: str
    state: HistoryState
    examined: int | None
    anomalies: int | None
    error_code: Literal["QUERY_FAILED", "TIMEOUT"] | None
    # Vrai : le lecteur n'a pas le droit de lecture du module sur ce périmètre ; compteurs retirés.
    masked: bool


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
