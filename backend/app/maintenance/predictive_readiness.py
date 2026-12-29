"""Données disponibles pour une maintenance prédictive (FINAL99 P12-16) : AUCUN modèle, AUCUNE prédiction.

Ce module ne prédit rien. Il mesure, dans les données déjà saisies (ordres de travail correctifs et relevés
d'horamètre), si les conditions préalables à l'entraînement d'un modèle sont réunies, et il le dit avec des
critères chiffrés, explicables et reproductibles. Le statut rendu est TOUJOURS « prédictif NON QUALIFIÉ » :
- `PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT` dès qu'un critère de données n'est pas rempli ;
- `PREDICTIVE_NOT_QUALIFIED_NO_MODEL` si tous les critères de données le sont : il n'existe toujours ni modèle
  entraîné, ni validation, ni suivi de dérive, ni versionnement (voir `PREREQUISITES`).

Définitions (période d'observation : de la première donnée de la portée à `cutoff`, maintenant au plus) :
- Panne signalée : OT CORRECTIF signalé avant `cutoff`, hors REJECTED/CANCELLED (même règle que la fiabilité).
- Panne étiquetée (« label ») : panne signalée, CLÔTURÉE avant `cutoff`, avec un diagnostic renseigné. Son
  étiquette est le code symptôme saisi au signalement : un symptôme DÉCLARÉ, pas un mode de défaillance
  confirmé (le diagnostic est un texte libre, non codifié). C'est la meilleure étiquette disponible, pas une
  étiquette approuvée.
- Suivi horamètre régulier : au moins 2 relevés HOUR_METER avant `cutoff` et écart médian entre relevés
  consécutifs au plus égal à `max_median_reading_gap_days`. Un engin sans relevé n'est jamais « régulier ».
  Des relevés datés du même instant (double saisie, correction) comptent pour un seul.
- Séparation temporelle : les pannes étiquetées signalées avant `history_start + split_share × durée` forment
  la partie entraînement, les suivantes la partie validation. Aucune donnée postérieure à `cutoff` n'est lue.
- Provenance : les OT et relevés ne portent aucune marque distinguant une donnée réelle d'une donnée fictive ;
  le critère `PROVENANCE` reste donc non rempli tant que cette marque n'existe pas. Dans une société marquée
  démonstration (`tenant.is_demo`), toutes les données sont fictives et le motif le dit.

Tous les seuils sont des VALEURS DE TRAVAIL NON QUALIFIÉES (aucune validation métier ni statistique) ; ils
sont renvoyés dans `parameters` avec cette mention. Les seuils de profondeur, de régularité des relevés et de
part des engins réguliers sont comparés avant arrondi de présentation. Lecture seule : rien n'est écrit,
rien n'est audité.

Isolation : RLS forcée (tenant courant) et sites de la permission `maintenance.reliability.read` ; un site
hors portée ou d'une autre société → 404. Exposé en lecture seule par `GET /maintenance/predictive-readiness`.
"""

import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from statistics import median
from typing import Any

from sqlalchemy import func, select

from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.fleet.contracts import vehicles_in_scope
from app.fleet.models import VehicleMeterReading
from app.maintenance.models import WorkOrder
from app.organization.contracts import is_demo_tenant, site_in_scope

METHOD_VERSION = "predictive-readiness-v4"
PERMISSION = "maintenance.reliability.read"
EXCLUDED = ("REJECTED", "CANCELLED")
WORKING_VALUE = "valeur de travail NON QUALIFIÉE"
DAY_SECONDS = Decimal(86400)
MICROSECOND = timedelta(microseconds=1)
DAY_MICROSECONDS = timedelta(days=1) // MICROSECOND

STATUS_DATA_ABSENT = "PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT"
STATUS_NO_MODEL = "PREDICTIVE_NOT_QUALIFIED_NO_MODEL"
STATUS_LABELS = {
    STATUS_DATA_ABSENT: "prédictif NON QUALIFIÉ — données représentatives absentes",
    STATUS_NO_MODEL: "prédictif NON QUALIFIÉ — aucun modèle entraîné ni validé",
}

# Conditions préalables qui ne relèvent pas des données saisies : aucune n'existe dans le code à ce jour.
PREREQUISITES: tuple[tuple[str, str], ...] = (
    ("DATASET_VERSIONING", "jeu de données figé et versionné (extraction datée, empreinte, provenance)"),
    (
        "APPROVED_LABELS",
        "étiquettes de pannes approuvées par l'atelier (mode de défaillance codifié, composant)",
    ),
    ("TRAIN_VALIDATION_PROTOCOL", "protocole écrit : séparation temporelle, engins et sites tenus à l'écart"),
    (
        "METRICS",
        "métriques acceptées : précision, rappel, délai d'anticipation, fausses alertes par heure-engin",
    ),
    ("BASELINE", "comparaison à une référence sans apprentissage (préventif par échéance, règles actuelles)"),
    ("MODEL_VERSIONING", "registre des modèles versionnés (données, code, paramètres, résultats)"),
    ("DRIFT_MONITORING", "suivi de la dérive des données et des performances après mise en service"),
    ("FIELD_ACCEPTANCE", "recette terrain documentée, revue humaine, aucune immobilisation automatique"),
)


@dataclass(frozen=True)
class ReadinessParameters:
    """Seuils de travail, tous NON QUALIFIÉS : à arbitrer par l'exploitant et un statisticien."""

    min_history_days: int = 365  # au moins un cycle annuel (saison des pluies)
    min_labels_per_symptom: int = 30  # pannes étiquetées pour le symptôme le mieux renseigné
    min_vehicles_with_labels: int = 10  # pour pouvoir tenir des engins à l'écart en validation
    min_labels_per_split: int = 10  # dans chacune des parties entraînement et validation
    split_share: Decimal = Decimal("0.7")  # part chronologique de la partie entraînement
    max_median_reading_gap_days: int = 7  # régularité des relevés d'horamètre
    # Décision D6 (29-12) : un engin relevé régulièrement puis abandonné ne reste pas « régulier ».
    max_last_reading_age_days: int = 14  # âge maximal du dernier relevé avant le cutoff
    min_regular_meter_share: Decimal = Decimal("0.8")  # part des engins actifs suivis régulièrement

    def __post_init__(self) -> None:
        if not Decimal("0") < self.split_share < Decimal("1"):
            raise ValueError("split_share doit être strictement compris entre 0 et 1")
        if not Decimal("0") <= self.min_regular_meter_share <= Decimal("1"):
            raise ValueError("min_regular_meter_share doit être compris entre 0 et 1")
        for name in (
            "min_history_days",
            "min_labels_per_symptom",
            "min_vehicles_with_labels",
            "min_labels_per_split",
            "max_median_reading_gap_days",
            "max_last_reading_age_days",
        ):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} doit être au moins 1")


@dataclass(frozen=True)
class Failure:
    vehicle_id: uuid.UUID
    symptom_code: str
    reported_at: datetime
    labelled: bool  # clôturée avant le cutoff avec un diagnostic renseigné


@dataclass(frozen=True)
class VehicleMeters:
    vehicle_id: uuid.UUID
    active: bool  # engin non réformé : seul compté dans la part des engins suivis
    reading_times: tuple[datetime, ...] = ()


@dataclass(frozen=True)
class ReadinessFacts:
    cutoff: datetime
    failures: tuple[Failure, ...] = ()
    vehicles: tuple[VehicleMeters, ...] = ()
    # Aucune source ne distingue aujourd'hui donnée réelle et donnée fictive (voir le docstring du module).
    provenance_known: bool = False
    demo_data: bool = False  # société marquée démonstration : toutes ses données sont fictives


@dataclass(frozen=True)
class Criterion:
    code: str
    label: str
    value: Decimal | int | None
    threshold: Decimal | int | None
    unit: str
    met: bool
    reason: str
    missing_data: bool = False


@dataclass(frozen=True)
class SymptomCount:
    symptom_code: str
    reported: int
    labelled: int
    vehicles_with_labels: int


@dataclass
class Readiness:
    method_version: str
    status: str
    status_label: str
    model_available: bool
    cutoff: datetime
    history_start: datetime | None
    history_days: Decimal | None
    split_at: datetime | None
    parameters: dict[str, Any]
    reported_failures: int
    labelled_failures: int
    vehicles_in_scope: int
    active_vehicles: int
    vehicles_with_labels: int
    regular_meter_vehicles: int
    by_symptom: list[SymptomCount]
    criteria: list[Criterion]
    prerequisites: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _days(delta: timedelta) -> Decimal:
    return (Decimal(delta.total_seconds()) / DAY_SECONDS).quantize(Decimal("0.01"))


def _median_gap_microseconds(times: tuple[datetime, ...]) -> Decimal | None:
    """Médiane exacte entre instants distincts (demi-microsecondes comprises), sans arrondi."""
    ordered = sorted(set(times))
    if len(ordered) < 2:
        return None
    gaps = [Decimal((b - a) // MICROSECOND) for a, b in pairwise(ordered)]
    return Decimal(median(gaps))


def median_gap_days(times: tuple[datetime, ...]) -> Decimal | None:
    """Écart médian en jours, arrondi uniquement pour présentation ; None sous 2 instants distincts."""
    gap = _median_gap_microseconds(times)
    return (gap / DAY_MICROSECONDS).quantize(Decimal("0.01")) if gap is not None else None


def _parameters(params: ReadinessParameters) -> dict[str, Any]:
    values: dict[str, Any] = {key: value for key, value in asdict(params).items()}
    values["qualification"] = WORKING_VALUE
    return values


def assess(facts: ReadinessFacts, params: ReadinessParameters | None = None) -> Readiness:
    """Règle pure et déterministe : mêmes faits, même résultat. Ne lit que les faits antérieurs au cutoff."""
    params = params or ReadinessParameters()
    cutoff = facts.cutoff
    if cutoff.utcoffset() is None:
        raise ValueError("cutoff doit porter un fuseau horaire")
    failures = [f for f in facts.failures if f.reported_at < cutoff]
    labelled = [f for f in failures if f.labelled]
    readings = {v.vehicle_id: tuple(t for t in v.reading_times if t < cutoff) for v in facts.vehicles}

    observed = [f.reported_at for f in failures] + [t for times in readings.values() for t in times]
    history_start = min(observed) if observed else None
    history = cutoff - history_start if history_start is not None else None
    history_days = _days(history) if history is not None else None
    split_at = (
        history_start + history * float(params.split_share)
        if history_start is not None and history is not None and history > timedelta(0)
        else None
    )

    symptoms: dict[str, list[Failure]] = defaultdict(list)
    for failure in failures:
        symptoms[failure.symptom_code].append(failure)
    by_symptom = sorted(
        (
            SymptomCount(
                symptom_code=code,
                reported=len(rows),
                labelled=sum(1 for r in rows if r.labelled),
                vehicles_with_labels=len({r.vehicle_id for r in rows if r.labelled}),
            )
            for code, rows in symptoms.items()
        ),
        key=lambda s: (-s.labelled, -s.reported, s.symptom_code),
    )
    best = by_symptom[0] if by_symptom else None
    labelled_vehicles = {f.vehicle_id for f in labelled}
    vehicles_with_labels = len(labelled_vehicles)
    # Engin transféré depuis : ses pannes restent dans la portée du site, pas lui.
    moved = len(labelled_vehicles - {v.vehicle_id for v in facts.vehicles})
    provenance_met = facts.provenance_known and not facts.demo_data

    active = [v for v in facts.vehicles if v.active]
    regular = 0
    stale = 0
    max_age = timedelta(days=params.max_last_reading_age_days)
    for vehicle in active:
        times = readings[vehicle.vehicle_id]
        gap = _median_gap_microseconds(times)
        if gap is None or gap > params.max_median_reading_gap_days * DAY_MICROSECONDS:
            continue
        if cutoff - max(times) > max_age:
            stale += 1  # relevés réguliers autrefois, plus rien depuis : engin abandonné ou compteur oublié
            continue
        regular += 1
    regular_share = (Decimal(regular) / Decimal(len(active))).quantize(Decimal("0.001")) if active else None
    # Comparaison rationnelle exacte : le ratio arrondi affiché ne décide jamais de la réussite.
    numerator, denominator = params.min_regular_meter_share.as_integer_ratio()
    regular_share_met = bool(active) and regular * denominator >= numerator * len(active)

    train = sum(1 for f in labelled if split_at is not None and f.reported_at < split_at)
    validation = sum(1 for f in labelled if split_at is not None and f.reported_at >= split_at)

    criteria = [
        Criterion(
            "HISTORY_DEPTH",
            "Profondeur d'historique (première donnée de la portée jusqu'au cutoff)",
            history_days,
            params.min_history_days,
            "jours",
            history is not None and history.days >= params.min_history_days,
            "aucune panne ni relevé d'horamètre dans la portée"
            if history_days is None
            else f"{history_days} jours observés (arrondis) pour {params.min_history_days} demandés ; "
            "seuil évalué avant arrondi",
            missing_data=history_days is None,
        ),
        Criterion(
            "LABELS_PER_SYMPTOM",
            "Pannes étiquetées du symptôme le mieux renseigné (symptôme déclaré, diagnostic renseigné)",
            best.labelled if best else 0,
            params.min_labels_per_symptom,
            "pannes",
            best is not None and best.labelled >= params.min_labels_per_symptom,
            "aucune panne corrective signalée dans la portée"
            if best is None
            else f"{best.symptom_code} : {best.labelled} pannes étiquetées sur {best.reported} signalées",
            missing_data=best is None,
        ),
        Criterion(
            "VEHICLES_WITH_LABELS",
            "Engins distincts ayant au moins une panne étiquetée",
            vehicles_with_labels,
            params.min_vehicles_with_labels,
            "engins",
            vehicles_with_labels >= params.min_vehicles_with_labels,
            f"{vehicles_with_labels} engins étiquetés, dont {moved} absents de la portée actuelle "
            f"({len(facts.vehicles)} engins)"
            if moved
            else f"{vehicles_with_labels} engins sur {len(facts.vehicles)} dans la portée",
        ),
        Criterion(
            "TEMPORAL_SPLIT",
            "Pannes étiquetées dans la partie la moins fournie (entraînement / validation chronologiques)",
            min(train, validation),
            params.min_labels_per_split,
            "pannes",
            split_at is not None and min(train, validation) >= params.min_labels_per_split,
            "historique vide ou ponctuel : séparation impossible"
            if split_at is None
            else f"entraînement {train}, validation {validation} "
            f"(coupure au {split_at.astimezone(UTC):%d/%m/%Y} UTC)",
            missing_data=split_at is None,
        ),
        Criterion(
            "METER_REGULARITY",
            "Part des engins actifs suivis régulièrement à l'horamètre",
            regular_share,
            params.min_regular_meter_share,
            "part (0 à 1)",
            regular_share_met,
            "aucun engin actif dans la portée"
            if regular_share is None
            else f"{regular} engins réguliers sur {len(active)} actifs "
            f"(écart médian ≤ {params.max_median_reading_gap_days} jours et dernier relevé de moins de "
            f"{params.max_last_reading_age_days} jours ; {stale} écartés pour relevé trop ancien ; "
            "seuils évalués avant arrondi)",
            missing_data=regular_share is None,
        ),
        Criterion(
            "PROVENANCE",
            "Distinction entre données réelles et données fictives",
            None,
            None,
            "—",
            provenance_met,
            "société de démonstration : toutes les données sont fictives"
            if facts.demo_data
            else "provenance connue"
            if facts.provenance_known
            else "aucune marque de provenance sur les OT et les relevés : données réelles et fictives "
            "indiscernables",
            missing_data=not provenance_met,
        ),
    ]
    status = STATUS_NO_MODEL if all(c.met for c in criteria) else STATUS_DATA_ABSENT
    return Readiness(
        method_version=METHOD_VERSION,
        status=status,
        status_label=STATUS_LABELS[status],
        model_available=False,
        cutoff=cutoff,
        history_start=history_start,
        history_days=history_days,
        split_at=split_at,
        parameters=_parameters(params),
        reported_failures=len(failures),
        labelled_failures=len(labelled),
        vehicles_in_scope=len(facts.vehicles),
        active_vehicles=len(active),
        vehicles_with_labels=vehicles_with_labels,
        regular_meter_vehicles=regular,
        by_symptom=by_symptom,
        criteria=criteria,
        prerequisites=[
            {"code": code, "status": "ABSENT", "detail": detail} for code, detail in PREREQUISITES
        ],
    )


def readiness_facts(auth: Authorized, site_id: uuid.UUID | None = None) -> ReadinessFacts:
    """Faits lus sous RLS et limités aux sites de `maintenance.reliability.read` ; 404 hors portée."""
    if auth.scope.permission != PERMISSION:
        raise AppError("PERMISSION_DENIED")
    db = auth.db
    if site_id is not None and site_in_scope(db, auth.scope, site_id) is None:
        raise AppError("NOT_FOUND")
    cutoff = auth.clock.now()
    sites = None if auth.scope.tenant_wide else auth.scope.site_ids
    if site_id is not None:
        sites = frozenset({site_id})
    demo_data = is_demo_tenant(db, auth.tenant_id)
    if sites is not None and not sites:
        return ReadinessFacts(cutoff=cutoff, demo_data=demo_data)
    scope = [] if sites is None else [WorkOrder.site_id.in_(sites)]
    diagnosed = func.length(func.btrim(func.coalesce(WorkOrder.diagnosis, ""))) > 0
    failures = tuple(
        Failure(
            vehicle_id=row.vehicle_id,
            symptom_code=row.symptom_code,
            reported_at=row.reported_at,
            labelled=bool(
                row.status == "CLOSED"
                and row.closed_at is not None
                and row.closed_at <= cutoff
                and row.diagnosed
            ),
        )
        for row in db.execute(
            select(
                WorkOrder.vehicle_id,
                WorkOrder.symptom_code,
                WorkOrder.reported_at,
                WorkOrder.status,
                WorkOrder.closed_at,
                diagnosed.label("diagnosed"),
            ).where(
                WorkOrder.tenant_id == auth.tenant_id,
                *scope,
                WorkOrder.kind == "CORRECTIVE",
                WorkOrder.status.not_in(EXCLUDED),
                WorkOrder.reported_at < cutoff,
            )
        ).all()
    )
    vehicles = vehicles_in_scope(db, sites, include_retired=True)
    times: dict[uuid.UUID, list[datetime]] = defaultdict(list)
    if vehicles:
        for vehicle_id, read_at in db.execute(
            select(VehicleMeterReading.vehicle_id, VehicleMeterReading.read_at).where(
                VehicleMeterReading.tenant_id == auth.tenant_id,
                VehicleMeterReading.vehicle_id.in_([v.vehicle_id for v in vehicles]),
                VehicleMeterReading.meter_kind == "HOUR_METER",
                VehicleMeterReading.read_at < cutoff,
            )
        ).all():
            times[vehicle_id].append(read_at)
    return ReadinessFacts(
        cutoff=cutoff,
        failures=failures,
        vehicles=tuple(
            VehicleMeters(v.vehicle_id, v.status != "RETIRED", tuple(sorted(times.get(v.vehicle_id, ()))))
            for v in vehicles
        ),
        demo_data=demo_data,
    )


def predictive_readiness(
    auth: Authorized, site_id: uuid.UUID | None = None, params: ReadinessParameters | None = None
) -> Readiness:
    """Évaluation de la disponibilité des données ; ne prédit rien et ne présente rien comme une IA."""
    return assess(readiness_facts(auth, site_id), params)
