"""Ce que les autres modules peuvent lire des pneus, sans exposer le modèle ORM."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.maintenance.tyre_models import Tyre


@dataclass(frozen=True)
class MountedTyre:
    tyre_id: uuid.UUID
    mounted_at: datetime


def mounted_tyre(db: Session, vehicle_id: uuid.UUID, position_code: str) -> MountedTyre | None:
    """Pneu monté à cette position (RLS), verrouillé contre un démontage simultané."""
    tyre = db.scalar(
        select(Tyre)
        .where(Tyre.vehicle_id == vehicle_id, Tyre.position_code == position_code, Tyre.status == "MOUNTED")
        .with_for_update()
    )
    if tyre is None or tyre.mounted_at is None:
        return None
    return MountedTyre(tyre.tyre_id, tyre.mounted_at)
