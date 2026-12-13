"""Compléments fictifs pour la galerie et les tests (P09-B) — hors recette et production.

- Complète `minefleet seed-fictif` : société `fictif-transport` uniquement, marquée `is_demo`.
- Abonnement d'essai sur un plan du catalogue, créé par le service plateforme audité.
- Capteurs de roue SIMULÉS, provenance `SIMULATED` exclusivement : portée par la
  passerelle, recopiée sur les capteurs puis sur les mesures (contraintes 0078 et 0095) ;
  identifiants, modèles et fabricant explicitement « simulés ».
- Registre créé par le service applicatif (permission, audit et activation commerciale vérifiées) ; mesures
  validées par `prepare_measurement` et écrites par `store_measurement`, sous mf_app (RLS).
- Aucune observation à examiner n'est créée : `review_evaluation` et `review_read` ne retiennent que les
  mesures PHYSICAL. Un faux capteur physique serait trompeur : le panneau de revue reste donc vide
  (docs/qa/UI_GALLERY.md).
"""

import math
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from app.billing import service as billing
from app.billing.models import SaaSPlan, TenantSubscription
from app.billing.schemas import SubscriptionCreate
from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_login_tenant_code
from app.iot import service as iot
from app.iot.measurement_ingestion import prepare_measurement
from app.iot.measurement_storage import store_measurement
from app.iot.measurements import WheelMeasurement
from app.iot.models import IoTGateway, IoTSensor
from app.iot.schemas import GatewayCreate, ManufacturerCreate, SensorCreate, SensorKind
from app.organization.models import Site, Tenant
from app.seed import SeedRefused, _Actor, _platform_admin, _user_id

TENANT_CODE = "fictif-transport"
ALLOWED_ENVIRONMENTS = ("local", "test", "ci")
SENSORS: tuple[tuple[str, SensorKind], ...] = (
    ("SIMULE-TPMS-01", "TPMS"),
    ("SIMULE-MOYEU-01", "HUB_TEMPERATURE"),
    ("SIMULE-SERRAGE-01", "WHEEL_LOOSENING"),
)
POINTS = 24  # un relevé toutes les 30 minutes sur les 12 dernières heures
STEP = timedelta(minutes=30)


def _admin(tenant_id: uuid.UUID, clock: Clock) -> _Actor:
    """Administrateur fictif : seul accès aux données, contexte tenant et permission posés par `_Actor`."""
    return _Actor(tenant_id, _user_id(tenant_id, f"admin@{TENANT_CODE}.example.com"), "CUSTOMER", clock)


def gallery_tenant(settings: Settings | None = None) -> uuid.UUID:
    """Société fictive cible ; refuse tout autre environnement, une société réelle ou un jeu déjà chargé."""
    settings = settings or get_settings()
    if settings.env not in ALLOWED_ENVIRONMENTS:
        raise SeedRefused(f"compléments de galerie refusés hors test (MF_ENV={settings.env})")
    with new_session() as db:
        set_login_tenant_code(db, TENANT_CODE)
        row = db.execute(select(Tenant.tenant_id, Tenant.is_demo).where(Tenant.code == TENANT_CODE)).first()
    if row is None:
        raise SeedRefused("société fictive absente : exécuter d'abord `minefleet seed-fictif`")
    tenant_id, is_demo = row
    if is_demo is not True:
        raise SeedRefused("société non marquée comme fictive")
    auth = _admin(tenant_id, SystemClock()).auth("iot.registry.manage")
    try:
        if auth.db.scalar(select(IoTGateway.gateway_id).where(IoTGateway.tenant_id == tenant_id).limit(1)):
            raise SeedRefused("des équipements IoT existent déjà dans la société fictive")
    finally:
        auth.db.close()
    return tenant_id


def _trial_subscription(tenant_id: uuid.UUID, clock: Clock) -> int:
    """Essai de 30 jours sur « Business » ; un abonnement vivant n'est pas remplacé."""
    auth = _admin(tenant_id, clock).auth("billing.subscription.read")
    try:
        live = select(TenantSubscription.subscription_id).where(
            TenantSubscription.tenant_id == tenant_id, TenantSubscription.status != "CANCELLED"
        )
        if auth.db.scalar(live.limit(1)) is not None:
            return 0
        plan_id = auth.db.execute(select(SaaSPlan.plan_id).where(SaaSPlan.code == "BUSINESS")).scalar_one()
    finally:
        auth.db.close()
    auth = _platform_admin(clock).auth("billing.subscription.manage")
    try:
        body = SubscriptionCreate(plan_id=plan_id, trial_days=30, notes="Essai fictif de la galerie")
        billing.create_subscription(auth, tenant_id, body)
    finally:
        auth.db.close()
    return 1


def _measurement(kind: SensorKind, index: int, measured_at: datetime) -> WheelMeasurement:
    """Courbe déterministe et plausible ; aucune valeur n'est issue d'un équipement."""
    wave = math.sin(index / 4)
    return WheelMeasurement(
        external_event_id=f"SIMULATED-{index:03d}",
        measured_at=measured_at,
        sensor_kind=kind,
        pressure_kpa=round(720 + 18 * wave, 1) if kind == "TPMS" else None,
        temperature_c=None if kind == "WHEEL_LOOSENING" else round(52 + 9 * wave, 1),
        wheel_loose=False if kind == "WHEEL_LOOSENING" else None,
    )


def seed_gallery(clock: Clock | None = None, settings: Settings | None = None) -> dict[str, int]:
    """Exige l'activation commerciale IoT (`minefleet iot-entitlement`) ; sinon le service refuse."""
    clock = clock or SystemClock()
    tenant_id = gallery_tenant(settings)
    subscriptions = _trial_subscription(tenant_id, clock)
    admin = _admin(tenant_id, clock)

    auth = admin.auth("iot.manufacturer.create")
    try:
        manufacturer = iot.create_manufacturer(auth, ManufacturerCreate(name="Fabricant simulé (fictif)"))
    finally:
        auth.db.close()
    auth = admin.auth("iot.registry.manage")
    try:
        site_id = auth.db.execute(select(Site.site_id).where(Site.code == "DEPOT-1")).scalar_one()
        gateway = iot.create_gateway(
            auth,
            GatewayCreate(
                site_id=site_id,
                manufacturer_id=manufacturer.manufacturer_id,
                external_id="SIMULE-PASSERELLE-01",
                model="Passerelle simulée",
                source_kind="SIMULATED",
            ),
        )
    finally:
        auth.db.close()

    last = clock.now() - timedelta(minutes=5)
    for external_id, kind in SENSORS:
        auth = admin.auth("iot.registry.manage")
        try:
            created = iot.create_sensor(
                auth,
                SensorCreate(
                    gateway_id=gateway.gateway_id,
                    manufacturer_id=manufacturer.manufacturer_id,
                    external_id=external_id,
                    model="Capteur simulé",
                    sensor_kind=kind,
                ),
            )
        finally:
            auth.db.close()
        # Le service a validé sa transaction : nouvelle session autorisée pour l'écriture des mesures.
        auth = admin.auth("iot.registry.manage")
        try:
            sensor = auth.db.execute(
                select(IoTSensor).where(IoTSensor.sensor_id == created.sensor_id)
            ).scalar_one()
            if sensor.source_kind != "SIMULATED":
                raise SeedRefused("provenance inattendue : seules des mesures SIMULATED sont autorisées")
            for index in range(POINTS):
                measured_at = last - STEP * (POINTS - 1 - index)
                event = prepare_measurement(
                    _measurement(kind, index, measured_at),
                    tenant_id=tenant_id,
                    sensor_id=sensor.sensor_id,
                    registered_sensor_kind=sensor.sensor_kind,
                    received_at=measured_at + timedelta(seconds=5),
                    future_tolerance=timedelta(minutes=1),
                    maximum_age=timedelta(hours=1),
                )
                store_measurement(auth.db, event, sensor)
            auth.db.commit()
        finally:
            auth.db.close()
    return {
        "subscriptions": subscriptions,
        "gateways": 1,
        "sensors": len(SENSORS),
        "measurements": len(SENSORS) * POINTS,
    }
