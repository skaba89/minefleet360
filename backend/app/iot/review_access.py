"""Internal authorized read contract for the future review center."""

from datetime import datetime
from uuid import UUID

from app.authz.dependencies import Authorized
from app.iot.review_projection import WheelReviewEvent, project_review_events
from app.iot.review_read import read_review_events


def authorized_review_history(
    auth: Authorized, *, site_id: UUID, start: datetime, end: datetime, limit: int = 100
) -> list[WheelReviewEvent]:
    return project_review_events(
        read_review_events(auth, site_id=site_id, start=start, end=end, limit=limit)
    )
