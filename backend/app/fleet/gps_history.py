"""GPS avancé : géofences, trajets, entrées/sorties de zones, immobilisations.

Voir docs/LIVRAISON_GPS_AVANCE.md.

Principes :
- L'historique de positions est une donnée sensible (rattachable à un conducteur) : lecture réservée,
  **finalité obligatoire** et chaque consultation est tracée dans le journal d'audit (MATRICE_RBAC, T-31).
- Fenêtre bornée (24 h) et nombre de points borné ; aucune interpolation : un trou de réception reste un trou.
- Les positions imprécises (> 100 m) ou physiquement incohérentes (saut > 150 km/h) ne comptent ni dans
  la distance ni dans les transitions de zone (pas d'alerte fantôme).
- Un message reçu en retard est replacé à son heure d'enregistrement et signalé comme tardif.
- La géolocalisation d'un navigateur ne garantit pas un suivi continu en arrière-plan : trous exposés.
- Chaque point porte sa qualité (écarté : imprécis, doublon d'horodatage, saut incohérent) et le drapeau
  d'horloge suspecte évalué à l'ingestion : une position douteuse est marquée, jamais corrigée.
- Arrêts atypiques et temps passé / d'attente par zone (P9-15) : calculés uniquement sur les points retenus,
  seuils en « valeur de travail » (docs/LIVRAISON_GPS_AVANCE.md) ; aucune estimation d'arrivée n'est dérivée
  d'une distance (règle de `app.dispatch.smart_eta`).
"""

import json
import math
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import AwareDatetime, BaseModel, Field, field_validator
from sqlalchemy import select, text, true

from app.audit.contracts import record
from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import StrictModel
from app.fleet.contracts import vehicle_facts
from app.fleet.gps_models import FleetGpsPosition
from app.organization.contracts import active_site_in_scope, site_in_scope

router = APIRouter(tags=["géolocalisation"], route_class=SecuredRoute)
GeofenceRead = Annotated[Authorized, Depends(Require("fleet.geofence.read"))]
GeofenceManage = Annotated[Authorized, Depends(Require("fleet.geofence.manage"))]
History = Annotated[Authorized, Depends(Require("fleet.gps.history"))]

Purpose = Literal[
    "OPERATIONS_REVIEW", "INCIDENT_INVESTIGATION", "MAINTENANCE_DIAGNOSIS", "SECURITY", "CLIENT_DISPUTE"
]
GeofenceKind = Literal[
    "SITE_BOUNDARY", "LOADING_AREA", "DUMP_AREA", "WORKSHOP", "FUEL_STATION", "RESTRICTED", "OTHER"
]
MAX_WINDOW = timedelta(hours=24)
MAX_TRACK_POINTS = 5000
MAX_FEED_POSITIONS = 50_000
LATE = timedelta(minutes=5)
FRESH = timedelta(minutes=2)
STALE = timedelta(minutes=30)


@dataclass(frozen=True)
class TrackThresholds:
    """Seuils de l'analyse de trajet (P12-14) : paramètres explicites, jamais cachés dans le calcul.

    Toutes les valeurs de `WORKING_THRESHOLDS` sont des **valeurs de travail NON QUALIFIÉES** par
    l'exploitation (docs/LIVRAISON_GPS_AVANCE.md, § P12-14) : aucune n'a été validée sur des trajets terrain.
    Elles fixent un calcul déterministe et reproductible ; les modifier change le résultat, jamais les
    positions mesurées.
    """

    # Trou de réception : au-delà, l'intervalle ne compte ni en distance, ni en arrêt, ni en temps de zone
    # mesuré.
    gap: timedelta = timedelta(minutes=10)
    # Arrêt : positions successives restées dans ce rayon autour de la mesure d'ancrage…
    stop_radius_m: float = 50.0
    # … pendant au moins cette durée (aucune vitesse instantanée utilisée : elle n'est pas toujours émise).
    stop_min: timedelta = timedelta(minutes=15)
    # Arrêt signalé « LONG_STOP » au-delà de cette durée (P9-15).
    atypical_stop_min: timedelta = timedelta(minutes=60)
    # Position écartée au-delà de cette précision annoncée.
    max_accuracy_m: float = 100.0
    # Position écartée si la vitesse implicite depuis le dernier point retenu dépasse cette valeur.
    max_speed_kmh: float = 150.0


WORKING_THRESHOLDS = TrackThresholds()
# Alias historiques (importés par d'autres modules et tests) : mêmes valeurs de travail.
GAP = WORKING_THRESHOLDS.gap
STOP_RADIUS_M = WORKING_THRESHOLDS.stop_radius_m
STOP_MIN = WORKING_THRESHOLDS.stop_min
MAX_ACCURACY_M = WORKING_THRESHOLDS.max_accuracy_m
MAX_SPEED_KMH = WORKING_THRESHOLDS.max_speed_kmh
ATYPICAL_STOP_MIN = WORKING_THRESHOLDS.atypical_stop_min
# Zones où un arrêt relève de l'exploitation normale ; la limite de site et la zone interdite n'en sont pas.
OPERATIONAL_KINDS = frozenset({"LOADING_AREA", "DUMP_AREA", "WORKSHOP", "FUEL_STATION", "OTHER"})

PointQuality = Literal["OK", "IMPRECISE", "DUPLICATE_TIME", "OUT_OF_ORDER", "IMPLAUSIBLE_JUMP"]
StopReason = Literal["OUTSIDE_OPERATIONAL_ZONES", "RESTRICTED_ZONE", "LONG_STOP"]


# --- Schémas -------------------------------------------------------------------------------------------


class GeofenceCreate(StrictModel):
    site_id: uuid.UUID
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    name: str = Field(min_length=2, max_length=120)
    kind: GeofenceKind
    # Ordre GeoJSON : [longitude, latitude], anneau fermé automatiquement.
    coordinates: list[tuple[float, float]] = Field(min_length=3, max_length=500)

    @field_validator("coordinates")
    @classmethod
    def _valid_points(cls, value: list[tuple[float, float]]) -> list[tuple[float, float]]:
        for lon, lat in value:
            if not (-180 <= lon <= 180 and -90 <= lat <= 90) or not (
                math.isfinite(lon) and math.isfinite(lat)
            ):
                raise ValueError("coordonnée hors limites")
        if len({(round(lon, 7), round(lat, 7)) for lon, lat in value}) < 3:
            raise ValueError("au moins trois sommets distincts")
        return value


class GeofenceOut(BaseModel):
    site_geofence_id: uuid.UUID
    site_id: uuid.UUID
    code: str
    name: str
    kind: GeofenceKind
    active: bool
    area_m2: float
    coordinates: list[tuple[float, float]]


class TrackPoint(BaseModel):
    latitude: float
    longitude: float
    speed_kmh: float | None
    heading_deg: float | None = None
    accuracy_m: float | None
    recorded_at: datetime
    received_at: datetime
    late: bool
    source: str
    # OK = retenu (distance, arrêts, zones) ; sinon motif de l'écart (point affiché, non utilisé).
    quality: PointQuality = "OK"
    # Évalué à l'ingestion (écart enregistrement / réception) ; None = position antérieure à l'évaluation.
    clock_skew_suspect: bool | None = None


class Stop(BaseModel):
    start: datetime
    end: datetime
    minutes: int
    latitude: float
    longitude: float
    # Zones actives couvrant la position d'ancrage de l'arrêt (mesurée, jamais estimée).
    geofence_ids: list[uuid.UUID] = Field(default_factory=list)
    atypical: bool = False
    atypical_reasons: list[StopReason] = Field(default_factory=list)


class ZoneTime(BaseModel):
    """Temps mesuré dans une zone : seules les mesures consécutives rapprochées (<= 10 min) comptent."""

    site_geofence_id: uuid.UUID
    geofence_name: str
    geofence_kind: GeofenceKind
    visits: int
    measured_minutes: float
    # Entre deux mesures dans la zone séparées par un trou de signal : présence non prouvée, non comptée.
    unmeasured_minutes: float
    # Temps d'attente : durée des arrêts (>= 15 min, 50 m) dont l'ancrage est dans la zone.
    stopped_minutes: float
    # Déjà dans la zone au premier point retenu / encore dedans au dernier : durées minorées par la fenêtre.
    inside_at_window_start: bool
    inside_at_window_end: bool


class Gap(BaseModel):
    start: datetime
    end: datetime
    minutes: int


class GeofenceEvent(BaseModel):
    vehicle_id: uuid.UUID
    vehicle_fleet_number: str | None
    site_geofence_id: uuid.UUID
    geofence_name: str
    geofence_kind: GeofenceKind
    event_type: Literal["ENTER", "EXIT"]
    occurred_at: datetime


class TrackOut(BaseModel):
    vehicle_id: uuid.UUID
    period_start: datetime
    period_end: datetime
    signal: Literal["FRESH", "STALE", "LOST", "NONE"]
    last_recorded_at: datetime | None
    points: list[TrackPoint]
    truncated: bool
    distance_km: float
    gaps: list[Gap]
    stops: list[Stop]
    late_points: int
    ignored_points: int
    geofence_events: list[GeofenceEvent]
    clock_suspect_points: int = 0
    # NO_OPERATIONAL_ZONE : aucune zone d'exploitation active sur le site, « hors zone » non jugeable.
    stop_classification: Literal["AVAILABLE", "NO_OPERATIONAL_ZONE"] = "NO_OPERATIONAL_ZONE"
    zone_times: list[ZoneTime] = Field(default_factory=list)


# --- Calculs purs --------------------------------------------------------------------------------------


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _precise(p: Any, thresholds: TrackThresholds = WORKING_THRESHOLDS) -> bool:
    return p.accuracy_m is None or p.accuracy_m <= thresholds.max_accuracy_m


def _jump(a: Any, b: Any, thresholds: TrackThresholds) -> bool:
    """Vitesse implicite de a vers b (b strictement postérieur) au-delà du seuil."""
    seconds = (b.recorded_at - a.recorded_at).total_seconds()
    meters = haversine_m(a.latitude, a.longitude, b.latitude, b.longitude)
    return bool(meters / seconds * 3.6 > thresholds.max_speed_kmh)


def _confirms_newcomer(points: list[Any], i: int, first: Any, thresholds: TrackThresholds) -> bool:
    """Décision D1 (29-12) : le point i, incompatible avec le premier point retenu, est-il confirmé par le
    point précis suivant (compatible avec lui, pas avec le premier) ? Alors le premier est aberrant."""
    newcomer = points[i]
    for q in points[i + 1 :]:
        if not _precise(q, thresholds) or q.recorded_at <= newcomer.recorded_at:
            continue
        return not _jump(newcomer, q, thresholds) and _jump(first, q, thresholds)
    return False


def classify(
    points: list[Any], thresholds: TrackThresholds = WORKING_THRESHOLDS, *, first_confirmed: bool = False
) -> list[PointQuality]:
    """Qualité de chaque point, dans l'ordre reçu ; la référence de cohérence est le dernier point retenu.

    Imprécis (> 100 m), même horodatage que le point retenu précédent (doublon, autre équipement par
    exemple), horodatage antérieur (hors ordre) ou vitesse implicite > 150 km/h : écarté, jamais corrigé.

    Premier point retenu (décision D1, règle gps-norm-2) : il n'a pas de prédécesseur, donc aucun contrôle de
    vitesse. Tant qu'aucun point compatible ne l'a confirmé, un point suivant incompatible qui est lui-même
    confirmé par le point précis d'après le remplace : le premier est alors écarté comme saut invraisemblable.
    `first_confirmed` : le premier point est une ancre déjà confirmée (normalisation incrémentale).
    """
    out: list[PointQuality] = []
    prev: Any | None = None
    prev_index = -1
    confirmed = first_confirmed
    for i, p in enumerate(points):
        if not _precise(p, thresholds):
            out.append("IMPRECISE")
            continue
        if prev is not None:
            seconds = (p.recorded_at - prev.recorded_at).total_seconds()
            if seconds == 0:
                out.append("DUPLICATE_TIME")
                continue
            if seconds < 0:
                out.append("OUT_OF_ORDER")
                continue
            if _jump(prev, p, thresholds):
                if confirmed or not _confirms_newcomer(points, i, prev, thresholds):
                    out.append("IMPLAUSIBLE_JUMP")
                    continue
                out[prev_index] = "IMPLAUSIBLE_JUMP"  # premier point jamais confirmé, démenti par deux points
                out.append("OK")
                prev, prev_index = p, i
                continue
            confirmed = True
        out.append("OK")
        prev, prev_index = p, i
    return out


def usable(points: list[Any], thresholds: TrackThresholds = WORKING_THRESHOLDS) -> list[Any]:
    """Points précis et cohérents : un saut à plus de 150 km/h depuis le dernier point retenu est écarté."""
    return [p for p, q in zip(points, classify(points, thresholds), strict=True) if q == "OK"]


def distance_km(points: list[Any], thresholds: TrackThresholds = WORKING_THRESHOLDS) -> float:
    """Distance parcourue d'après les mesures GPS : somme des distances géodésiques (haversine, sphère de
    6 371 km) entre positions retenues successives ; un trou de réception n'est pas compté.

    Ce n'est **ni une distance routière** (aucune source cartographique de pistes en vigueur), ni une
    estimation : elle minore le parcours réel (tracé rectiligne entre deux mesures).
    """
    total = 0.0
    for a, b in pairwise(points):
        if b.recorded_at - a.recorded_at <= thresholds.gap:
            total += haversine_m(a.latitude, a.longitude, b.latitude, b.longitude)
    return round(total / 1000, 3)


def gaps(points: list[Any], thresholds: TrackThresholds = WORKING_THRESHOLDS) -> list[Gap]:
    return [
        Gap(
            start=a.recorded_at,
            end=b.recorded_at,
            minutes=int((b.recorded_at - a.recorded_at).total_seconds() // 60),
        )
        for a, b in pairwise(points)
        if b.recorded_at - a.recorded_at > thresholds.gap
    ]


def stop_runs(points: list[Any], thresholds: TrackThresholds = WORKING_THRESHOLDS) -> list[tuple[int, int]]:
    """Immobilisation : points successifs restés dans `stop_radius_m` de l'ancre pendant au moins `stop_min`.

    Renvoie les index (ancre, dernier point) ; un trou de signal (> `gap`) coupe l'arrêt. Valeurs de travail.
    """
    found: list[tuple[int, int]] = []
    i = 0
    while i < len(points):
        anchor = points[i]
        j = i
        while (
            j + 1 < len(points)
            and haversine_m(
                anchor.latitude, anchor.longitude, points[j + 1].latitude, points[j + 1].longitude
            )
            <= thresholds.stop_radius_m
            and points[j + 1].recorded_at - points[j].recorded_at <= thresholds.gap
        ):
            j += 1
        if points[j].recorded_at - anchor.recorded_at >= thresholds.stop_min:
            found.append((i, j))
            i = j + 1
        else:
            i += 1
    return found


def _stop(points: list[Any], i: int, j: int) -> Stop:
    anchor = points[i]
    return Stop(
        start=anchor.recorded_at,
        end=points[j].recorded_at,
        minutes=int((points[j].recorded_at - anchor.recorded_at).total_seconds() // 60),
        latitude=anchor.latitude,
        longitude=anchor.longitude,
    )


def stops(points: list[Any], thresholds: TrackThresholds = WORKING_THRESHOLDS) -> list[Stop]:
    return [_stop(points, i, j) for i, j in stop_runs(points, thresholds)]


def stop_reasons(
    minutes: float,
    zone_kinds: set[str],
    operational_configured: bool,
    thresholds: TrackThresholds = WORKING_THRESHOLDS,
) -> list[StopReason]:
    """Motifs déterministes d'arrêt atypique (zones de l'ancrage, durée) ; liste vide = arrêt ordinaire."""
    reasons: list[StopReason] = []
    if operational_configured and not zone_kinds & OPERATIONAL_KINDS:
        reasons.append("OUTSIDE_OPERATIONAL_ZONES")
    if "RESTRICTED" in zone_kinds:
        reasons.append("RESTRICTED_ZONE")
    if minutes >= thresholds.atypical_stop_min.total_seconds() / 60:
        reasons.append("LONG_STOP")
    return reasons


def classified_stops(
    points: list[Any],
    inside: dict[uuid.UUID, set[uuid.UUID]],
    kinds: dict[uuid.UUID, str],
    thresholds: TrackThresholds = WORKING_THRESHOLDS,
) -> tuple[list[Stop], list[tuple[int, int]]]:
    """Arrêts avec zones d'ancrage et motifs d'atypie ; `kinds` = zones actives du site (id -> type)."""
    operational = any(k in OPERATIONAL_KINDS for k in kinds.values())
    runs = stop_runs(points, thresholds)
    out: list[Stop] = []
    for i, j in runs:
        stop = _stop(points, i, j)
        zone_ids = sorted(inside.get(points[i].gps_position_id, set()) & set(kinds), key=str)
        reasons = stop_reasons(
            (points[j].recorded_at - points[i].recorded_at).total_seconds() / 60,
            {kinds[z] for z in zone_ids},
            operational,
            thresholds,
        )
        out.append(
            stop.model_copy(
                update={"geofence_ids": zone_ids, "atypical": bool(reasons), "atypical_reasons": reasons}
            )
        )
    return out, runs


def zone_times(
    points: list[Any],
    inside: dict[uuid.UUID, set[uuid.UUID]],
    fences: dict[uuid.UUID, Any],
    runs: list[tuple[int, int]],
    thresholds: TrackThresholds = WORKING_THRESHOLDS,
) -> list[ZoneTime]:
    """Temps mesuré, non mesuré et d'attente par zone visitée, à partir des seuls points retenus.

    Aucune présence n'est inventée : entre deux mesures dans la zone séparées par plus de 10 min, le temps est
    « non mesuré » ; un passage entre deux mesures hors zone n'est pas vu. Les arrêts sont attribués à la zone
    de leur position d'ancrage.
    """
    member = [inside.get(p.gps_position_id, set()) & set(fences) for p in points]
    result: list[ZoneTime] = []
    for gid in sorted({g for m in member for g in m}, key=str):
        flags = [gid in m for m in member]
        visits = sum(1 for k, f in enumerate(flags) if f and (k == 0 or not flags[k - 1]))
        measured = unmeasured = 0.0
        for k in range(1, len(points)):
            if flags[k - 1] and flags[k]:
                minutes = (points[k].recorded_at - points[k - 1].recorded_at).total_seconds() / 60
                if points[k].recorded_at - points[k - 1].recorded_at <= thresholds.gap:
                    measured += minutes
                else:
                    unmeasured += minutes
        stopped = sum(
            (points[j].recorded_at - points[i].recorded_at).total_seconds() / 60 for i, j in runs if flags[i]
        )
        result.append(
            ZoneTime(
                site_geofence_id=gid,
                geofence_name=fences[gid].name,
                geofence_kind=fences[gid].kind,
                visits=visits,
                measured_minutes=round(measured, 1),
                unmeasured_minutes=round(unmeasured, 1),
                stopped_minutes=round(stopped, 1),
                inside_at_window_start=flags[0],
                inside_at_window_end=flags[-1],
            )
        )
    return result


def transitions(
    ordered: list[Any], inside: dict[uuid.UUID, set[uuid.UUID]], geofence_ids: set[uuid.UUID]
) -> list[tuple[uuid.UUID, Literal["ENTER", "EXIT"], datetime]]:
    """Transitions d'appartenance zone par zone ; le premier point fixe l'état initial (pas d'événement)."""
    events: list[tuple[uuid.UUID, Literal["ENTER", "EXIT"], datetime]] = []
    previous: set[uuid.UUID] | None = None
    for p in ordered:
        current = inside.get(p.gps_position_id, set()) & geofence_ids
        if previous is not None:
            events.extend((g, "ENTER", p.recorded_at) for g in sorted(current - previous))
            events.extend((g, "EXIT", p.recorded_at) for g in sorted(previous - current))
        previous = current
    return events


def signal(last: datetime | None, now: datetime) -> Literal["FRESH", "STALE", "LOST", "NONE"]:
    if last is None:
        return "NONE"
    age = now - last
    return "FRESH" if age <= FRESH else "STALE" if age <= STALE else "LOST"


# --- Géofences -----------------------------------------------------------------------------------------


_GEOFENCE_SELECT = """
SELECT site_geofence_id, site_id, code, name, kind, active, ST_Area(area) AS area_m2,
       ST_AsGeoJSON(area::geometry) AS geojson
FROM site_geofence
"""


def _geofence_out(row: Any) -> GeofenceOut:
    ring = json.loads(row.geojson)["coordinates"][0]
    return GeofenceOut(
        site_geofence_id=row.site_geofence_id,
        site_id=row.site_id,
        code=row.code,
        name=row.name,
        kind=row.kind,
        active=row.active,
        area_m2=round(float(row.area_m2), 1),
        coordinates=[(float(c[0]), float(c[1])) for c in ring],
    )


@router.get("/geofences", response_model=list[GeofenceOut])
def list_geofences(
    auth: GeofenceRead, site_id: uuid.UUID | None = None, include_inactive: bool = False
) -> list[GeofenceOut]:
    # Même 404 pour un site inexistant, d'une autre société (RLS) ou hors portée (MATRICE_RBAC §1.1.6).
    if site_id is not None and site_in_scope(auth.db, auth.scope, site_id) is None:
        raise AppError("NOT_FOUND")
    rows = auth.db.execute(
        text(
            _GEOFENCE_SELECT
            + " WHERE (CAST(:site AS uuid) IS NULL OR site_id = CAST(:site AS uuid))"
            + " AND (active OR :inactive) ORDER BY code"
        ),
        {"site": str(site_id) if site_id else None, "inactive": include_inactive},
    ).all()
    return [_geofence_out(r) for r in rows if auth.scope.covers_site(r.site_id)]


@router.post("/geofences", status_code=status.HTTP_201_CREATED, response_model=GeofenceOut)
def create_geofence(body: GeofenceCreate, auth: GeofenceManage) -> GeofenceOut:
    if active_site_in_scope(auth.db, auth.scope, body.site_id) is None:
        raise AppError("REFERENCE_NOT_FOUND", details=[{"field": "site_id"}])
    ring = list(body.coordinates)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    wkt = "POLYGON((" + ", ".join(f"{lon:.7f} {lat:.7f}" for lon, lat in ring) + "))"
    geofence_id = auth.db.execute(
        text(
            "INSERT INTO site_geofence (tenant_id, site_id, code, name, kind, area, created_by, updated_by) "
            "VALUES (CAST(:t AS uuid), CAST(:s AS uuid), :code, :name, :kind, ST_GeogFromText(:wkt), "
            "CAST(:u AS uuid), CAST(:u AS uuid)) RETURNING site_geofence_id"
        ),
        {
            "t": str(auth.tenant_id),
            "s": str(body.site_id),
            "code": body.code,
            "name": body.name,
            "kind": body.kind,
            "wkt": "SRID=4326;" + wkt,
            "u": str(auth.user_id),
        },
    ).scalar_one()
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action="fleet.geofence.create",
        entity_type="site_geofence",
        entity_id=geofence_id,
        site_id=body.site_id,
        actor_user_id=auth.user_id,
        after={"code": body.code, "kind": body.kind, "vertices": len(ring) - 1},
    )
    out = _geofence_out(
        auth.db.execute(
            text(_GEOFENCE_SELECT + " WHERE site_geofence_id = CAST(:i AS uuid)"), {"i": str(geofence_id)}
        ).one()
    )
    auth.db.commit()
    return out


@router.post("/geofences/{site_geofence_id}/deactivate", response_model=GeofenceOut)
def deactivate_geofence(site_geofence_id: uuid.UUID, auth: GeofenceManage) -> GeofenceOut:
    row = auth.db.execute(
        text("SELECT site_id FROM site_geofence WHERE site_geofence_id = CAST(:i AS uuid) FOR UPDATE"),
        {"i": str(site_geofence_id)},
    ).one_or_none()
    if row is None or not auth.scope.covers_site(row.site_id):
        raise AppError("NOT_FOUND")
    auth.db.execute(
        text(
            "UPDATE site_geofence SET active = false, updated_by = CAST(:u AS uuid) "
            "WHERE site_geofence_id = CAST(:i AS uuid)"
        ),
        {"i": str(site_geofence_id), "u": str(auth.user_id)},
    )
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action="fleet.geofence.deactivate",
        entity_type="site_geofence",
        entity_id=site_geofence_id,
        site_id=row.site_id,
        actor_user_id=auth.user_id,
    )
    out = _geofence_out(
        auth.db.execute(
            text(_GEOFENCE_SELECT + " WHERE site_geofence_id = CAST(:i AS uuid)"),
            {"i": str(site_geofence_id)},
        ).one()
    )
    auth.db.commit()
    return out


# --- Historique et événements de zone -------------------------------------------------------------------


def _window(
    auth: Authorized, period_start: datetime | None, period_end: datetime | None
) -> tuple[datetime, datetime]:
    now = auth.clock.now()
    end = min(period_end or now, now)
    start = period_start or end - timedelta(hours=6)
    if start >= end:
        raise AppError("END_BEFORE_START")
    if end - start > MAX_WINDOW:
        raise AppError("VALIDATION_ERROR", details=[{"field": "from", "type": "window_too_long"}])
    return start, end


def _geofences_of(auth: Authorized, site_ids: set[uuid.UUID]) -> dict[uuid.UUID, Any]:
    if not site_ids:
        return {}
    rows = auth.db.execute(
        text(
            "SELECT site_geofence_id, site_id, name, kind FROM site_geofence "
            "WHERE active AND site_id = ANY(CAST(:s AS uuid[]))"
        ),
        {"s": [str(s) for s in site_ids]},
    ).all()
    return {r.site_geofence_id: r for r in rows}


def _inside(
    auth: Authorized, position_ids: list[uuid.UUID], geofence_ids: set[uuid.UUID]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    if not position_ids or not geofence_ids:
        return {}
    result: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for pid, gid in auth.db.execute(
        text(
            "SELECT p.gps_position_id, g.site_geofence_id FROM fleet_gps_position p "
            "JOIN site_geofence g ON g.site_geofence_id = ANY(CAST(:g AS uuid[])) "
            "AND ST_Covers(g.area, ST_SetSRID(ST_MakePoint(p.longitude, p.latitude), 4326)::geography) "
            "WHERE p.gps_position_id = ANY(CAST(:p AS uuid[]))"
        ),
        {"g": [str(g) for g in geofence_ids], "p": [str(p) for p in position_ids]},
    ).all():
        result[pid].add(gid)
    return result


def _audit_history(
    auth: Authorized,
    action: str,
    entity_id: uuid.UUID | None,
    site_id: uuid.UUID | None,
    purpose: str,
    start: datetime,
    end: datetime,
) -> None:
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action=action,
        entity_type="vehicle" if entity_id else "site",
        entity_id=entity_id,
        site_id=site_id,
        actor_user_id=auth.user_id,
        reason=purpose,
        after={"from": start.isoformat(), "to": end.isoformat()},
    )


@router.get("/vehicles/{vehicle_id}/gps/track", response_model=TrackOut)
def vehicle_track(
    vehicle_id: uuid.UUID,
    auth: History,
    purpose: Purpose,
    period_start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    period_end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
) -> TrackOut:
    facts = vehicle_facts(auth.db, [vehicle_id]).get(vehicle_id)
    if facts is None or not auth.scope.covers_site(facts.site_id):
        raise AppError("NOT_FOUND")
    start, end = _window(auth, period_start, period_end)
    # Engin passé d'un site à l'autre : un lecteur limité à des sites ne voit que les positions relevées sur
    # ceux-ci, jamais celles de l'ancien site (LIVE_LOCATION_AND_INTERFACE.md, comme `gps_latest_read`).
    readable = true() if auth.scope.tenant_wide else FleetGpsPosition.site_id.in_(auth.scope.site_ids)
    rows = list(
        auth.db.execute(
            select(FleetGpsPosition)
            .where(
                FleetGpsPosition.vehicle_id == vehicle_id,
                readable,
                FleetGpsPosition.recorded_at >= start,
                FleetGpsPosition.recorded_at < end,
            )
            .order_by(FleetGpsPosition.recorded_at, FleetGpsPosition.gps_position_id)
            .limit(MAX_TRACK_POINTS + 1)
        ).scalars()
    )
    truncated = len(rows) > MAX_TRACK_POINTS
    rows = rows[:MAX_TRACK_POINTS]
    last = auth.db.execute(
        select(FleetGpsPosition.recorded_at)
        .where(FleetGpsPosition.vehicle_id == vehicle_id, readable)
        .order_by(FleetGpsPosition.recorded_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    qualities = classify(rows)
    kept = [p for p, q in zip(rows, qualities, strict=True) if q == "OK"]
    fences = _geofences_of(auth, {facts.site_id})
    inside = _inside(auth, [p.gps_position_id for p in kept], set(fences))
    found_stops, runs = classified_stops(kept, inside, {g: f.kind for g, f in fences.items()})
    events = [
        GeofenceEvent(
            vehicle_id=vehicle_id,
            vehicle_fleet_number=facts.fleet_number,
            site_geofence_id=gid,
            geofence_name=fences[gid].name,
            geofence_kind=fences[gid].kind,
            event_type=kind,
            occurred_at=at,
        )
        for gid, kind, at in transitions(kept, inside, set(fences))
    ]
    _audit_history(auth, "fleet.gps.track.read", vehicle_id, facts.site_id, purpose, start, end)
    out = TrackOut(
        vehicle_id=vehicle_id,
        period_start=start,
        period_end=end,
        signal=signal(last, auth.clock.now()),
        last_recorded_at=last,
        points=[
            TrackPoint(
                latitude=p.latitude,
                longitude=p.longitude,
                speed_kmh=p.speed_kmh,
                heading_deg=p.heading_deg,
                accuracy_m=p.accuracy_m,
                recorded_at=p.recorded_at,
                received_at=p.received_at,
                late=p.received_at - p.recorded_at > LATE,
                source=p.source,
                quality=q,
                clock_skew_suspect=p.clock_skew_suspect,
            )
            for p, q in zip(rows, qualities, strict=True)
        ],
        truncated=truncated,
        distance_km=distance_km(kept),
        gaps=gaps(kept),
        stops=found_stops,
        late_points=sum(1 for p in rows if p.received_at - p.recorded_at > LATE),
        ignored_points=len(rows) - len(kept),
        geofence_events=events,
        clock_suspect_points=sum(1 for p in rows if p.clock_skew_suspect),
        stop_classification=(
            "AVAILABLE"
            if any(f.kind in OPERATIONAL_KINDS for f in fences.values())
            else "NO_OPERATIONAL_ZONE"
        ),
        zone_times=zone_times(kept, inside, fences, runs),
    )
    auth.db.commit()
    return out


@router.get("/gps/geofence-events", response_model=list[GeofenceEvent])
def geofence_events(
    auth: History,
    site_id: uuid.UUID,
    purpose: Purpose,
    period_start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    period_end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
) -> list[GeofenceEvent]:
    """Entrées et sorties de zones de tous les engins d'un site sur la fenêtre (24 h max)."""
    # Site inexistant, d'une autre société (RLS) ou hors portée : même 404 que la route de trajet,
    # jamais une liste vide qui laisserait croire à un site sans événement (P12-14b).
    if site_in_scope(auth.db, auth.scope, site_id) is None:
        raise AppError("NOT_FOUND")
    start, end = _window(auth, period_start, period_end)
    rows = list(
        auth.db.execute(
            select(FleetGpsPosition)
            .where(
                FleetGpsPosition.site_id == site_id,
                FleetGpsPosition.recorded_at >= start,
                FleetGpsPosition.recorded_at < end,
            )
            .order_by(
                FleetGpsPosition.vehicle_id, FleetGpsPosition.recorded_at, FleetGpsPosition.gps_position_id
            )
            .limit(MAX_FEED_POSITIONS + 1)
        ).scalars()
    )
    if len(rows) > MAX_FEED_POSITIONS:
        raise AppError("VALIDATION_ERROR", details=[{"field": "from", "type": "too_many_positions"}])
    fences = _geofences_of(auth, {site_id})
    by_vehicle: dict[uuid.UUID, list[Any]] = defaultdict(list)
    for p in rows:
        by_vehicle[p.vehicle_id].append(p)
    kept_by_vehicle = {v: usable(points) for v, points in by_vehicle.items()}
    inside = _inside(
        auth, [p.gps_position_id for points in kept_by_vehicle.values() for p in points], set(fences)
    )
    fleet = vehicle_facts(auth.db, set(by_vehicle))
    events = [
        GeofenceEvent(
            vehicle_id=vid,
            vehicle_fleet_number=fleet[vid].fleet_number if vid in fleet else None,
            site_geofence_id=gid,
            geofence_name=fences[gid].name,
            geofence_kind=fences[gid].kind,
            event_type=kind,
            occurred_at=at,
        )
        for vid, points in kept_by_vehicle.items()
        for gid, kind, at in transitions(points, inside, set(fences))
    ]
    _audit_history(auth, "fleet.gps.geofence_events.read", None, site_id, purpose, start, end)
    auth.db.commit()
    return sorted(events, key=lambda e: (e.occurred_at, str(e.vehicle_id)))
