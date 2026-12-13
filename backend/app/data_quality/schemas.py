from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel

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
