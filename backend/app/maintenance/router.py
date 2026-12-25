import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import IfMatch, Page, Pagination, etag
from app.core.idempotency import optional_idempotency_key
from app.ingestion.field_replay import FieldReplay
from app.maintenance import preventive_declarations, preventive_evaluate, preventive_service, service
from app.maintenance.predictive_readiness import WORKING_VALUE, predictive_readiness
from app.maintenance.predictive_schemas import PredictiveReadinessOut
from app.maintenance.preventive_complete import complete_preventive_due
from app.maintenance.preventive_completion_read import preventive_completion_context
from app.maintenance.preventive_plan_inputs import (
    PreventivePlanCreate,
    PreventivePlanSuspend,
    ServiceDeclarationCreate,
    ServiceDeclarationDecide,
)
from app.maintenance.preventive_revise import revise_plan
from app.maintenance.preventive_schedule import schedule_preventive_order
from app.maintenance.preventive_schemas import (
    PreventiveCompletionContextOut,
    PreventiveCompletionIn,
    PreventiveCompletionOut,
    PreventiveDueOut,
    PreventiveEvaluateIn,
    PreventiveEvaluationOut,
    PreventivePlanOut,
    PreventivePlanStatusOut,
    PreventiveScheduledOrderOut,
    ServiceDeclarationOut,
    SiteDueOut,
)
from app.maintenance.preventive_suspend import suspend_plan
from app.maintenance.preventive_write import create_plan
from app.maintenance.schemas import (
    LabourCreate,
    MechanicOut,
    WorkOrderCreate,
    WorkOrderDecision,
    WorkOrderOut,
    WorkOrderProgress,
    WorkOrderStatus,
)

router = APIRouter(tags=["maintenance"], route_class=SecuredRoute)

WorkOrderRead = Annotated[Authorized, Depends(Require("maintenance.work_order.read"))]
ReliabilityRead = Annotated[Authorized, Depends(Require("maintenance.reliability.read"))]
WorkOrderManage = Annotated[Authorized, Depends(Require("maintenance.work_order.manage"))]
WorkOrderExecute = Annotated[Authorized, Depends(Require("maintenance.work_order.execute"))]
PreventiveRead = Annotated[Authorized, Depends(Require("maintenance.preventive.read"))]
PreventiveManage = Annotated[Authorized, Depends(Require("maintenance.preventive.manage"))]


def _tagged(out: WorkOrderOut, response: Response) -> WorkOrderOut:
    response.headers["ETag"] = etag(out.row_version)
    return out


@router.get("/work-orders", response_model=Page[WorkOrderOut], response_model_exclude_unset=True)
def list_work_orders(
    auth: WorkOrderRead,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    vehicle_id: uuid.UUID | None = None,
    status_filter: Annotated[WorkOrderStatus | None, Query(alias="status")] = None,
    open_only: bool = False,
) -> Page[WorkOrderOut]:
    items, total = service.list_work_orders(
        auth, page, site_id=site_id, vehicle_id=vehicle_id, status=status_filter, open_only=open_only
    )
    return Page(
        items=service.work_orders_out(auth, items), page=page.page, page_size=page.page_size, total=total
    )


@router.get("/work-orders/{work_order_id}", response_model=WorkOrderOut, response_model_exclude_unset=True)
def get_work_order(work_order_id: uuid.UUID, auth: WorkOrderRead, response: Response) -> WorkOrderOut:
    order = service.work_order_in_scope(auth, work_order_id)
    return _tagged(service.work_orders_out(auth, [order], detail=True)[0], response)


@router.post(
    "/work-orders",
    status_code=status.HTTP_201_CREATED,
    response_model=WorkOrderOut,
    response_model_exclude_unset=True,
)
def create_work_order(
    body: WorkOrderCreate,
    auth: Annotated[Authorized, Depends(Require("maintenance.work_order.request"))],
    response: Response,
    idempotency_key: Annotated[str | None, Depends(optional_idempotency_key)],
) -> WorkOrderOut:
    if idempotency_key is None:
        return _tagged(service.create_work_order(auth, body), response)
    # Signalement de panne rejoué depuis l'outbox terrain : clé liée au tenant ET au compte, corps empreinté,
    # droits et périmètre revérifiés à chaque envoi.
    # `fuel_gap` absent reste hors empreinte : un signalement en attente sur un téléphone avant l'ajout de ce
    # champ garde la même clé.
    content = body.model_dump(mode="json", exclude=None if body.fuel_gap else {"fuel_gap"})
    payload = json.dumps(content, sort_keys=True, separators=(",", ":")).encode("utf-8")
    # Chaque envoi est tracé dans le journal d'ingestion (flux FIELD_REPLAY, P11-09).
    replay = FieldReplay(
        auth,
        "work_order",
        key=idempotency_key,
        path="/work-orders",
        payload=payload,
        site_id=None,
        event_at=body.reported_at,
        event_field="reported_at",
    )
    with replay.guard():
        owned = replay.claim()
        if owned.replay is not None:
            if owned.replay.resource_type != "work_order":
                raise AppError("IDEMPOTENCY_KEY_REUSED")
            order = service.work_order_in_scope(auth, owned.replay.resource_id)
            response.headers["Idempotency-Replayed"] = "true"
            return _tagged(service.work_orders_out(auth, [order], detail=True)[0], response)
        return _tagged(service.create_work_order(auth, body, idempotency_claim=owned), response)


@router.post(
    "/work-orders/{work_order_id}/decision", response_model=WorkOrderOut, response_model_exclude_unset=True
)
def decide_work_order(
    work_order_id: uuid.UUID,
    body: WorkOrderDecision,
    auth: WorkOrderManage,
    version: IfMatch,
    response: Response,
) -> WorkOrderOut:
    return _tagged(service.decide(auth, work_order_id, body, version), response)


@router.post(
    "/work-orders/{work_order_id}/progress", response_model=WorkOrderOut, response_model_exclude_unset=True
)
def progress_work_order(
    work_order_id: uuid.UUID,
    body: WorkOrderProgress,
    auth: WorkOrderExecute,
    version: IfMatch,
    response: Response,
    idempotency_key: Annotated[str | None, Depends(optional_idempotency_key)],
) -> WorkOrderOut:
    if idempotency_key is None:
        return _tagged(service.progress(auth, work_order_id, body, version), response)
    payload = json.dumps(
        {"if_match": version, "body": body.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    # Note d'atelier rejouée depuis la file terrain : chaque envoi est tracé dans le journal d'ingestion
    # (flux FIELD_REPLAY, contrat field-work-order-note, P12-11). Aucun horodatage métier dans le corps.
    replay = FieldReplay(
        auth,
        "work_order_note",
        key=idempotency_key,
        path=f"/work-orders/{work_order_id}/progress",
        payload=payload,
        site_id=None,
        event_at=None,
        event_field=None,
        work_order_id=work_order_id,
    )
    with replay.guard():
        if body.action != "NOTE":
            raise AppError(
                "VALIDATION_ERROR", details=[{"field": "Idempotency-Key", "type": "unsupported_action"}]
            )
        owned = replay.claim()
        if owned.is_replay:
            if (
                owned.replay is None
                or owned.replay.resource_type != "work_order"
                or owned.replay.resource_id != work_order_id
            ):
                raise AppError("IDEMPOTENCY_KEY_REUSED")
            order = service.work_order_in_scope(auth, work_order_id)
            service._ensure_executor(auth, order)
            return _tagged(service.work_orders_out(auth, [order], detail=True)[0], response)
        return _tagged(
            service.progress(auth, work_order_id, body, version, idempotency_claim=owned), response
        )


@router.post(
    "/work-orders/{work_order_id}/labour",
    status_code=status.HTTP_201_CREATED,
    response_model=WorkOrderOut,
    response_model_exclude_unset=True,
)
def add_work_order_labour(
    work_order_id: uuid.UUID, body: LabourCreate, auth: WorkOrderExecute, response: Response
) -> WorkOrderOut:
    return _tagged(service.add_labour(auth, work_order_id, body), response)


@router.get("/maintenance-mechanics", response_model=list[MechanicOut])
def list_mechanics(auth: WorkOrderManage, site_id: uuid.UUID | None = None) -> list[MechanicOut]:
    # Mécaniciens assignables sur un site (rôle MECHANIC ou WORKSHOP_CHIEF) ; aucun site → liste vide.
    return service.mechanics(auth, site_id) if site_id is not None else []


@router.get("/vehicles/{vehicle_id}/preventive-plans", response_model=list[PreventivePlanOut])
def list_vehicle_preventive_plans(
    vehicle_id: uuid.UUID, auth: PreventiveRead, active_only: bool = False
) -> list[PreventivePlanOut]:
    return [
        PreventivePlanOut.model_validate(item)
        for item in preventive_service.plans_for_vehicle(auth, vehicle_id, active_only=active_only)
    ]


@router.get("/vehicles/{vehicle_id}/preventive-dues", response_model=list[PreventiveDueOut])
def list_vehicle_preventive_dues(vehicle_id: uuid.UUID, auth: PreventiveRead) -> list[PreventiveDueOut]:
    return [
        PreventiveDueOut.model_validate(item)
        for item in preventive_service.dues_for_vehicle(auth, vehicle_id)
    ]


@router.post("/preventive-dues/evaluate", response_model=PreventiveEvaluationOut)
def evaluate_preventive_dues(body: PreventiveEvaluateIn, auth: PreventiveManage) -> PreventiveEvaluationOut:
    # Enregistre les échéances dues (idempotent) ; aucun OT créé : l'atelier planifie ensuite.
    return preventive_evaluate.evaluate_site_dues(auth, body.site_id)


@router.get("/preventive-dues", response_model=Page[SiteDueOut])
def list_preventive_dues(
    auth: PreventiveRead,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    status: Literal["DUE", "SCHEDULED", "COMPLETED", "CANCELLED"] | None = None,
    open_only: bool = False,
) -> Page[SiteDueOut]:
    # open_only : échéances à traiter (dues ou OT planifié).
    statuses: list[Literal["DUE", "SCHEDULED", "COMPLETED", "CANCELLED"]] = (
        [status] if status is not None else (["DUE", "SCHEDULED"] if open_only else [])
    )
    return preventive_evaluate.list_site_dues(auth, site_id, statuses, page)


@router.get("/vehicles/{vehicle_id}/preventive-status", response_model=list[PreventivePlanStatusOut])
def get_vehicle_preventive_status(
    vehicle_id: uuid.UUID, auth: PreventiveRead
) -> list[PreventivePlanStatusOut]:
    # Calcul à la lecture, sans rien enregistrer : jalon le plus récent + relevés depuis ce jalon.
    return preventive_declarations.plan_statuses(auth, vehicle_id)


@router.get("/vehicles/{vehicle_id}/preventive-declarations", response_model=list[ServiceDeclarationOut])
def list_vehicle_service_declarations(
    vehicle_id: uuid.UUID, auth: PreventiveRead
) -> list[ServiceDeclarationOut]:
    return [
        ServiceDeclarationOut.model_validate(item)
        for item in preventive_declarations.declarations_for_vehicle(auth, vehicle_id)
    ]


@router.post(
    "/preventive-declarations",
    status_code=status.HTTP_201_CREATED,
    response_model=ServiceDeclarationOut,
)
def create_service_declaration(
    body: ServiceDeclarationCreate, auth: PreventiveManage
) -> ServiceDeclarationOut:
    return ServiceDeclarationOut.model_validate(preventive_declarations.declare(auth, body))


@router.post("/preventive-declarations/{declaration_id}/decide", response_model=ServiceDeclarationOut)
def decide_service_declaration(
    declaration_id: uuid.UUID, body: ServiceDeclarationDecide, auth: PreventiveManage
) -> ServiceDeclarationOut:
    return ServiceDeclarationOut.model_validate(preventive_declarations.decide(auth, declaration_id, body))


@router.post(
    "/preventive-plans",
    status_code=status.HTTP_201_CREATED,
    response_model=PreventivePlanOut,
)
def create_preventive_plan(body: PreventivePlanCreate, auth: PreventiveManage) -> PreventivePlanOut:
    return PreventivePlanOut.model_validate(create_plan(auth, body))


@router.post("/preventive-plans/{plan_id}/suspend", response_model=PreventivePlanOut)
def suspend_preventive_plan(
    plan_id: uuid.UUID,
    body: PreventivePlanSuspend,
    auth: PreventiveManage,
    version: IfMatch,
    response: Response,
) -> PreventivePlanOut:
    plan = suspend_plan(auth, plan_id, body, version)
    response.headers["ETag"] = etag(plan.row_version)
    return PreventivePlanOut.model_validate(plan)


@router.post("/preventive-plans/{plan_id}/revise", response_model=PreventivePlanOut)
def revise_preventive_plan(
    plan_id: uuid.UUID,
    body: PreventivePlanCreate,
    auth: PreventiveManage,
    version: IfMatch,
    response: Response,
) -> PreventivePlanOut:
    plan = revise_plan(auth, plan_id, body, version)
    response.headers["ETag"] = etag(plan.row_version)
    return PreventivePlanOut.model_validate(plan)


@router.post(
    "/preventive-dues/{due_id}/schedule",
    status_code=status.HTTP_200_OK,
    response_model=PreventiveScheduledOrderOut,
)
def schedule_preventive_due(due_id: uuid.UUID, auth: PreventiveManage) -> PreventiveScheduledOrderOut:
    """Planifier une échéance éligible ; rejouer retourne le même ordre de travail."""
    return PreventiveScheduledOrderOut(work_order_id=schedule_preventive_order(auth, due_id))


@router.post(
    "/work-orders/{work_order_id}/complete-preventive",
    response_model=PreventiveCompletionOut,
)
def complete_preventive_work_order(
    work_order_id: uuid.UUID,
    body: PreventiveCompletionIn,
    auth: PreventiveManage,
) -> PreventiveCompletionOut:
    """Finaliser l'échéance liée après la clôture conforme de l'OT."""
    approval_ids: dict[str, uuid.UUID] = {}
    if body.odometer_approval_id is not None:
        approval_ids["ODOMETER_KM"] = body.odometer_approval_id
    if body.hour_meter_approval_id is not None:
        approval_ids["HOUR_METER"] = body.hour_meter_approval_id
    changed = complete_preventive_due(
        auth,
        work_order_id,
        approval_ids,
        as_of=auth.clock.now(),
    )
    return PreventiveCompletionOut(
        work_order_id=work_order_id,
        status="COMPLETED",
        changed=changed,
    )


@router.get(
    "/work-orders/{work_order_id}/preventive-completion",
    response_model=PreventiveCompletionContextOut,
)
def get_preventive_completion(
    work_order_id: uuid.UUID, auth: PreventiveManage
) -> PreventiveCompletionContextOut:
    return preventive_completion_context(auth, work_order_id)


@router.get("/maintenance/predictive-readiness", response_model=PredictiveReadinessOut)
def get_predictive_readiness(
    auth: ReliabilityRead, site_id: uuid.UUID | None = None
) -> PredictiveReadinessOut:
    """Données disponibles pour un futur modèle : diagnostic en lecture seule, aucune prédiction."""
    result = predictive_readiness(auth, site_id)
    return PredictiveReadinessOut.model_validate(
        {**result.as_dict(), "thresholds_qualification": WORKING_VALUE}
    )
