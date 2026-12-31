"""Fin retenue d'une mission (D4-B, décisions F1 et F2 du 31-12-2026), source unique des lectures qui comptent
les missions terminées (chiffre d'affaires, répartition des coûts, coût par engin, indicateurs dispatch).

Une mission peut être rouverte (`REOPENED`) puis terminée à nouveau : le journal garde alors plusieurs
événements `COMPLETED`. Règle :
- F1 : une mission rouverte ne compte pas comme terminée tant qu'elle n'est pas terminée de nouveau
  (statut courant `COMPLETED` exigé) ;
- F2 : sa date de fin est la DERNIÈRE fin (`max`), qui peut donc changer de période après une réouverture.

Sans réouverture (une seule fin), le résultat est celui des lectures d'avant : même mission, même date.
Lecture sous la RLS de l'appelant (aucun filtre de société ici, comme les requêtes qui l'utilisent).
"""

from sqlalchemy import Subquery, func, select

from app.dispatch.models import Mission, MissionEvent


def last_completion() -> Subquery:
    """Une ligne par mission terminée : `mission_id`, `completed_at` (dernière fin)."""
    return (
        select(MissionEvent.mission_id, func.max(MissionEvent.occurred_at).label("completed_at"))
        .join(Mission, Mission.mission_id == MissionEvent.mission_id)
        .where(MissionEvent.event_type == "COMPLETED", Mission.status == "COMPLETED")
        .group_by(MissionEvent.mission_id)
        .subquery("last_completion")
    )
