"""Paramètres des contrôles de qualité, réglables par société (FINAL99 P9-08, migration 0114).

Les valeurs par défaut sont des **valeurs de travail** : choisies pour rendre le contrôle utilisable,
elles ne sont validées par aucun exploitant et sont présentées comme telles (`origin = "VALEUR_DE_TRAVAIL"`).
Une société peut les remplacer ; chaque réglage est en ajout seul, motivé et journalisé. Une valeur vide rend
la valeur de travail.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.data_quality.schemas import CheckCode, QualityThresholdOut, QualityThresholdSet

Origin = Literal["VALEUR_DE_TRAVAIL", "SOCIETE"]


@dataclass(frozen=True)
class Parameter:
    check: CheckCode
    # Sert aussi de nom de paramètre lié dans la requête du contrôle : unique dans tout le module.
    code: str
    unit: str
    default: Decimal
    minimum: Decimal
    maximum: Decimal
    label: str


PARAMETERS: tuple[Parameter, ...] = (
    Parameter(
        "ROTATION_COMPLETED_WITHOUT_WEIGHING",
        "grace_hours",
        "h",
        Decimal(24),
        Decimal(1),
        Decimal(168),
        "Délai laissé pour enregistrer la pesée après le déchargement",
    ),
    Parameter(
        "GPS_WITHOUT_ASSIGNMENT",
        "tolerance_minutes",
        "min",
        Decimal(30),
        Decimal(0),
        Decimal(720),
        "Tolérance avant le début et après la fin d'une affectation",
    ),
    Parameter(
        "GPS_TRACKER_REJECTIONS",
        "min_messages",
        "messages",
        Decimal(20),
        Decimal(1),
        Decimal(100000),
        "Nombre minimal de messages journalisés pour juger un traceur",
    ),
    Parameter(
        "GPS_TRACKER_REJECTIONS",
        "max_rejected_percent",
        "%",
        Decimal(10),
        Decimal(0),
        Decimal(100),
        "Part maximale de messages refusés ou mis en quarantaine",
    ),
)
BY_KEY: dict[tuple[str, str], Parameter] = {(p.check, p.code): p for p in PARAMETERS}
assert len({p.code for p in PARAMETERS}) == len(PARAMETERS), "nom de paramètre partagé entre contrôles"


@dataclass(frozen=True)
class Effective:
    parameter: Parameter
    value: Decimal
    origin: Origin
    set_at: datetime | None
    reason: str | None


def current(db: Session, tenant_id: UUID) -> dict[tuple[str, str], Effective]:
    """Valeur appliquée de chaque paramètre pour la société du contexte."""
    rows = db.execute(
        text(
            "SELECT DISTINCT ON (check_code, parameter_code) check_code, parameter_code, value, set_at, "
            "reason "
            "FROM data_quality_threshold WHERE tenant_id = :tenant "
            "ORDER BY check_code, parameter_code, seq DESC"
        ),
        {"tenant": tenant_id},
    ).all()
    latest = {(row.check_code, row.parameter_code): row for row in rows}
    out: dict[tuple[str, str], Effective] = {}
    for key, parameter in BY_KEY.items():
        row = latest.get(key)
        if row is None or row.value is None:
            out[key] = Effective(
                parameter,
                parameter.default,
                "VALEUR_DE_TRAVAIL",
                row.set_at if row else None,
                row.reason if row else None,
            )
        else:
            out[key] = Effective(parameter, Decimal(row.value), "SOCIETE", row.set_at, row.reason)
    return out


def bind_values(effective: dict[tuple[str, str], Effective]) -> dict[str, Decimal]:
    return {e.parameter.code: e.value for e in effective.values()}


def snapshot(effective: dict[tuple[str, str], Effective], check: str) -> dict[str, Any] | None:
    """Paramètres appliqués à un contrôle, figés dans le résultat et dans l'anomalie (lignage)."""
    used = {
        e.parameter.code: {"value": str(e.value), "unit": e.parameter.unit, "origin": e.origin}
        for (code, _), e in effective.items()
        if code == check
    }
    return used or None


def _out(e: Effective) -> QualityThresholdOut:
    p = e.parameter
    return QualityThresholdOut(
        check_code=p.check,
        parameter_code=p.code,
        label=p.label,
        unit=p.unit,
        value=float(e.value),
        default_value=float(p.default),
        minimum=float(p.minimum),
        maximum=float(p.maximum),
        origin=e.origin,
        set_at=e.set_at,
        reason=e.reason,
    )


def list_thresholds(auth: Authorized) -> list[QualityThresholdOut]:
    effective = current(auth.db, auth.tenant_id)
    return [_out(effective[(p.check, p.code)]) for p in PARAMETERS]


def set_threshold(auth: Authorized, body: QualityThresholdSet) -> QualityThresholdOut:
    """Nouvelle valeur d'un paramètre pour la société, motivée et journalisée.

    `value` absente : retour à la valeur de travail.
    """
    check_code, parameter_code = body.check_code, body.parameter_code
    parameter = BY_KEY.get((check_code, parameter_code))
    if parameter is None:
        raise AppError("VALIDATION_ERROR", details=[{"field": "parameter_code", "type": "unknown"}])
    reason = body.reason.strip()
    if len(reason) < 10:
        raise AppError("VALIDATION_ERROR", details=[{"field": "reason", "type": "string_too_short"}])
    value = None if body.value is None else Decimal(str(body.value)).quantize(Decimal("0.001"))
    if value is not None and not parameter.minimum <= value <= parameter.maximum:
        raise AppError(
            "VALIDATION_ERROR",
            details=[
                {
                    "field": "value",
                    "type": "range",
                    "min": str(parameter.minimum),
                    "max": str(parameter.maximum),
                }
            ],
        )
    before = current(auth.db, auth.tenant_id)[(check_code, parameter_code)]
    auth.db.execute(
        text(
            "INSERT INTO data_quality_threshold (tenant_id, check_code, parameter_code, value, reason, "
            "set_by, "
            "set_at) VALUES (:tenant, :check, :parameter, :value, :reason, :actor, :at)"
        ),
        {
            "tenant": auth.tenant_id,
            "check": check_code,
            "parameter": parameter_code,
            "value": value,
            "reason": reason,
            "actor": auth.user_id,
            "at": auth.clock.now(),
        },
    )
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="data_quality.threshold.set",
        entity_type="data_quality_threshold",
        reason=reason,
        before={
            "check_code": check_code,
            "parameter": parameter_code,
            "value": str(before.value),
            "origin": before.origin,
        },
        after={
            "check_code": check_code,
            "parameter": parameter_code,
            "value": str(value if value is not None else parameter.default),
            "origin": "SOCIETE" if value is not None else "VALEUR_DE_TRAVAIL",
        },
        changed_fields=("value",),
    )
    out = _out(current(auth.db, auth.tenant_id)[(check_code, parameter_code)])
    auth.db.commit()
    return out
