"""Réponse GPS de supervision : jamais de coordonnées qualifiées de live sans fraîcheur."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class GpsLatestPositionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    vehicle_id: uuid.UUID
    site_id: uuid.UUID
    latitude: float
    longitude: float
    speed_kmh: float | None
    heading_deg: float | None = None
    accuracy_m: float | None
    recorded_at: datetime
    received_at: datetime
    source: Literal["PHONE", "TRACKER"] = "TRACKER"
    source_active: bool = True
    # Drapeau d'ingestion (écart enregistrement / réception au-delà de la tolérance) ; None = non évalué.
    # Une position à l'horloge suspecte n'est jamais présentée comme actuelle (P9-15).
    clock_skew_suspect: bool | None = None
