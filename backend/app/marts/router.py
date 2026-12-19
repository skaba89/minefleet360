"""API analytique des data marts (FINAL99 P11-11) : lecture paginée et export CSV, en lecture seule.

Une route par fait, parce qu'une route porte une seule permission. La lecture reprend la permission de
l'écran source (production → `dispatch.indicators.read`, carburant → `fuel.stock.read`, maintenance et
disponibilité → `maintenance.reliability.read`, rotations → `dispatch.indicators.read`) ; l'export, une
permission `analytics.*.export` aux rôles identiques (vérifié par test).
"""

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.http import Pagination
from app.marts import service
from app.marts.schemas import AvailabilityPage, FuelPage, MaintenancePage, ProductionPage, RotationPage

router = APIRouter(tags=["analytique"], route_class=SecuredRoute)

From = Annotated[date, Query(alias="from", description="Premier jour local (inclus).")]
To = Annotated[date, Query(alias="to", description="Dernier jour local (inclus) ; 366 jours au plus.")]
SiteId = Annotated[uuid.UUID | None, Query(description="Site ; hors périmètre : 404.")]
VehicleId = Annotated[uuid.UUID | None, Query(description="Engin ; hors périmètre : 404.")]
MaterialId = Annotated[uuid.UUID | None, Query(description="Matière.")]
CSV: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {}}, "description": "CSV UTF-8 (BOM), séparateur « ; »."}
}

ProductionRead = Annotated[Authorized, Depends(Require("dispatch.indicators.read"))]
ProductionExport = Annotated[Authorized, Depends(Require("analytics.production.export"))]
FuelRead = Annotated[Authorized, Depends(Require("fuel.stock.read"))]
FuelExport = Annotated[Authorized, Depends(Require("analytics.fuel.export"))]
MaintenanceRead = Annotated[Authorized, Depends(Require("maintenance.reliability.read"))]
MaintenanceExport = Annotated[Authorized, Depends(Require("analytics.maintenance.export"))]
# P12-12 : même lecture que l'écran des temps de rotation (`/dispatch-indicators/cycles`).
RotationsRead = Annotated[Authorized, Depends(Require("dispatch.indicators.read"))]
RotationsExport = Annotated[Authorized, Depends(Require("analytics.rotations.export"))]


def _csv(auth: Authorized, fact: str, q: service.Query) -> Response:
    out = service.export(auth, fact, q)
    auth.db.commit()  # journal d'export
    return Response(
        out.content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers=service.export_headers(fact, out, q),
    )


@router.get("/analytics/production", response_model=ProductionPage)
def read_production(
    auth: ProductionRead,
    page: Pagination,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    material_id: MaterialId = None,
) -> dict[str, object]:
    """Production pesée par site, jour local et matière (vue `mart_site_production_day`)."""
    q = service.Query(period_from, period_to, site_id, None, material_id)
    return service.read(auth, "production", q, page)


@router.get("/analytics/production/export", response_class=Response, responses=CSV)
def export_production(
    auth: ProductionExport,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    material_id: MaterialId = None,
) -> Response:
    """Même contenu que la lecture, sans identifiant technique ; export journalisé et borné."""
    return _csv(auth, "production", service.Query(period_from, period_to, site_id, None, material_id))


@router.get("/analytics/fuel", response_model=FuelPage)
def read_fuel(
    auth: FuelRead,
    page: Pagination,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
) -> dict[str, object]:
    """Sorties de carburant par engin, site et jour local (vue `mart_vehicle_fuel_day`)."""
    q = service.Query(period_from, period_to, site_id, vehicle_id, None)
    return service.read(auth, "fuel", q, page)


@router.get("/analytics/fuel/export", response_class=Response, responses=CSV)
def export_fuel(
    auth: FuelExport,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
) -> Response:
    """Même contenu que la lecture, sans identifiant technique ; export journalisé et borné."""
    return _csv(auth, "fuel", service.Query(period_from, period_to, site_id, vehicle_id, None))


@router.get("/analytics/maintenance", response_model=MaintenancePage)
def read_maintenance(
    auth: MaintenanceRead,
    page: Pagination,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
) -> dict[str, object]:
    """OT clôturés par engin et jour local (vue `mart_vehicle_maintenance_day`)."""
    q = service.Query(period_from, period_to, site_id, vehicle_id, None)
    return service.read(auth, "maintenance", q, page)


@router.get("/analytics/maintenance/export", response_class=Response, responses=CSV)
def export_maintenance(
    auth: MaintenanceExport,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
) -> Response:
    """Même contenu que la lecture, sans identifiant technique ; export journalisé et borné."""
    return _csv(auth, "maintenance", service.Query(period_from, period_to, site_id, vehicle_id, None))


@router.get("/analytics/availability", response_model=AvailabilityPage)
def read_availability(
    auth: MaintenanceRead,
    page: Pagination,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
) -> dict[str, object]:
    """Disponibilité par engin et jour local (fonction `app.mart_vehicle_availability_day`)."""
    q = service.Query(period_from, period_to, site_id, vehicle_id, None)
    return service.read(auth, "availability", q, page)


@router.get("/analytics/availability/export", response_class=Response, responses=CSV)
def export_availability(
    auth: MaintenanceExport,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
) -> Response:
    """Même contenu que la lecture, sans identifiant technique ; export journalisé et borné."""
    return _csv(auth, "availability", service.Query(period_from, period_to, site_id, vehicle_id, None))


@router.get("/analytics/rotations", response_model=RotationPage)
def read_rotations(
    auth: RotationsRead,
    page: Pagination,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
    material_id: MaterialId = None,
) -> dict[str, object]:
    """Une ligne par rotation terminée, jour local du déchargement (vue `mart_rotation`, migration 0121)."""
    q = service.Query(period_from, period_to, site_id, vehicle_id, material_id)
    return service.read(auth, "rotations", q, page)


@router.get("/analytics/rotations/export", response_class=Response, responses=CSV)
def export_rotations(
    auth: RotationsExport,
    period_from: From,
    period_to: To,
    site_id: SiteId = None,
    vehicle_id: VehicleId = None,
    material_id: MaterialId = None,
) -> Response:
    """Même contenu que la lecture, sans identifiant technique ni personne ; export journalisé et borné."""
    return _csv(auth, "rotations", service.Query(period_from, period_to, site_id, vehicle_id, material_id))
