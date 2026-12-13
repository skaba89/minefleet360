"""Rappels de la tour de contrôle (P03-C) : calculés à la lecture, rien n'est enregistré, envoyé ni décidé.

Un signal que personne n'a pris en compte passe en rappel, puis en escalade :
- rappel : adressé à son responsable ou, à défaut, aux personnes habilitées à le traiter sur son site ;
- escalade : adressé en plus à toutes ces personnes habilitées.
Les délais sont des choix de produit (docs/CONTROL_TOWER.md), pas une norme ni un seuil de sécurité.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, false, func, or_

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.control_tower.schemas import SignalReminder
from app.control_tower.sources import within


@dataclass(frozen=True)
class ReminderRule:
    # États d'origine dans lesquels personne n'a encore pris le signal en compte.
    waiting: frozenset[str]
    remind_after: timedelta
    escalate_after: timedelta
    # Permission qui permet de traiter le signal dans son module.
    handle: str


# Délais comptés depuis l'échéance du module si elle existe, sinon depuis le début du signal.
RULES: dict[str, ReminderRule] = {
    "WHEEL_REVIEW": ReminderRule(
        frozenset({"UNREVIEWED", "QUALIFIED", "ASSIGNED"}),
        timedelta(hours=1),
        timedelta(hours=4),
        "iot.review.decide",
    ),
    "GPS_ALERT": ReminderRule(
        frozenset({"ONGOING", "ENDED"}), timedelta(minutes=30), timedelta(hours=2), "fleet.gps_alert.manage"
    ),
    "FUEL_STOCK_ALERT": ReminderRule(
        frozenset({"ACTIVE"}), timedelta(hours=4), timedelta(hours=24), "fuel.alert.acknowledge"
    ),
    "FUEL_PUMP_ANOMALY": ReminderRule(
        frozenset({"OPEN"}), timedelta(hours=24), timedelta(hours=72), "fuel.anomaly.manage"
    ),
    "HSE_ACTION": ReminderRule(frozenset({"OPEN"}), timedelta(0), timedelta(days=3), "hse.incident.manage"),
}


def reminder_level(row: Any, now: datetime) -> SignalReminder | None:
    rule = RULES.get(row.source)
    if rule is None or row.source_state not in rule.waiting:
        return None
    since = row.due_at or row.occurred_at
    if since + rule.escalate_after <= now:
        return "ESCALATED"
    return "REMINDER" if since + rule.remind_after <= now else None


def addressed_to_me(auth: Authorized, columns: Any) -> ColumnElement[bool]:
    """Rappels adressés à l'utilisateur, parmi les signaux qu'il a déjà le droit de lire."""
    now, c = auth.clock.now(), columns
    since = func.coalesce(c.due_at, c.occurred_at)
    addressed = []
    for source, rule in RULES.items():
        scope = evaluate(auth.principal, rule.handle)
        handler = within(scope, c.site_id) if scope is not None else false()
        late = since <= now - rule.escalate_after
        addressed.append(
            and_(
                c.source == source,
                c.source_state.in_(sorted(rule.waiting)),
                since <= now - rule.remind_after,
                or_(
                    c.responsible_id == auth.user_id,
                    and_(handler, or_(c.responsible_id.is_(None), late)),
                ),
            )
        )
    return or_(*addressed)
