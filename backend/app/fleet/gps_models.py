"""Historique GPS immuable ; aucune confiance implicite dans l'ID équipement."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class FleetGpsPosition(Base):
    __tablename__ = "fleet_gps_position"
    __mapper_args__ = {"eager_defaults": True}

    gps_position_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    device_id: Mapped[str] = mapped_column(String, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False, server_default="TRACKER")
    phone_share_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Identité du futur canal différé ; NULL pour les positions live et traceurs.
    client_point_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    client_point_fingerprint: Mapped[str | None] = mapped_column(String)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    speed_kmh: Mapped[float | None] = mapped_column(Float)
    # Cap mesuré par l'équipement (0 = nord, sens horaire) ; NULL s'il n'est pas transmis (0060).
    heading_deg: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Qualité §1.3 (`INTEGRATION_GPS_OFFLINE`) évaluée à l'ingestion : « tardif » et
    # « décalage d'horloge » au-delà des seuils configurables (0084). NULL = antérieur
    # à l'évaluation ; les deux horodatages restent stockés, jamais corrigés.
    late: Mapped[bool | None] = mapped_column()
    clock_skew_suspect: Mapped[bool | None] = mapped_column()


class FleetGpsQuarantinedPosition(Base):
    """Parking des points refusés pour horodatage futur (0094).

    Trace du refus contractuel : les deux horodatages restent tels quels,
    jamais corrigés ; la ligne ne nourrit ni rétention des positions, ni
    alertes, ni métriques. Le rejet motivé par l'exploitation (DISCARDED)
    exige un acteur, un instant et un motif (CHECK). La purge suit la
    décision de rétention du ledger brut (§1.5), pas de cycle automatique.
    """

    __tablename__ = "fleet_gps_quarantined_position"
    __mapper_args__ = {"eager_defaults": True}

    gps_quarantine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    device_id: Mapped[str] = mapped_column(String, nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    speed_kmh: Mapped[float | None] = mapped_column(Float)
    heading_deg: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False, server_default="FUTURE_TIMESTAMP")
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="PENDING")
    discarded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discard_reason: Mapped[str | None] = mapped_column(String)
