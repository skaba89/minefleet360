"""Configuration par variables d'environnement (préfixe MF_). Aucun secret par défaut."""

import base64
import binascii
from datetime import timedelta
from functools import lru_cache
from ipaddress import ip_address
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

Environment = Literal["local", "test", "ci", "staging", "production"]

# Délai d'exécution SQL du moteur applicatif (app/core/db.py, DB_STATEMENT_TIMEOUT_MS, ST-85) : borne haute
# de MF_DB_LOCK_TIMEOUT_MS. Copie, car db.py importe ce module ; l'égalité est vérifiée par un test.
DB_STATEMENT_TIMEOUT_MS = 30_000


def _is_private_or_https(url: str) -> bool:
    """HTTP en clair réservé à un nom de conteneur (sans point) ou à une adresse privée."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not host or parts.username or parts.query or parts.fragment:
        return False
    if parts.scheme != "http":
        return parts.scheme == "https"
    try:
        return ip_address(host).is_private
    except ValueError:
        return "." not in host


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MF_", extra="ignore")

    env: Environment = "local"

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "minefleet"
    app_password: SecretStr = Field(validation_alias="MF_APP_PASSWORD")
    # Absent du processus API en déploiement (moindre privilège) : requis seulement pour les migrations.
    owner_password: SecretStr | None = Field(default=None, validation_alias="MF_OWNER_PASSWORD")

    jwt_secret: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"

    # Valeurs de développement provisoires (USER_STORIES §0.5) : à arbitrer avant pilote (Q21, Q22).
    access_token_ttl: timedelta = timedelta(minutes=15)
    session_max_age: timedelta = timedelta(hours=12)
    refresh_grace_period: timedelta = timedelta(seconds=30)
    invitation_ttl: timedelta = timedelta(days=7)
    reset_token_ttl: timedelta = timedelta(hours=1)
    # Fenêtre pendant laquelle un rejeu hors ligne est garanti sans double effet (D-14, à valider au pilote).
    # Rétention des positions GPS (jours) appliquée par `minefleet purge-gps` ; 7 jours minimum en base.
    gps_retention_days: int = Field(default=180, ge=7, le=3650)
    # Qualité §1.3 (`INTEGRATION_GPS_OFFLINE`) : au-delà de ce retard, la position est
    # stockée avec `late` (recalcul des états concernés hors périmètre de ce drapeau).
    gps_late_threshold_seconds: int = Field(default=900, ge=0, le=86400)
    # Écart |received_at − recorded_at| au-delà duquel la position est marquée
    # `clock_skew_suspect` (§1.3 : conserver les deux horodatages, jamais corriger).
    gps_clock_skew_tolerance_seconds: int = Field(default=300, ge=0, le=86400)
    # Canal GPS différé expérimental : aucune activation implicite.
    gps_deferred_enabled: bool = False
    # Ingestion HTTP des passerelles IoT (P04-A) : aucune activation implicite, et aucune valeur par
    # défaut pour les seuils de revue : l'exploitant doit fournir des limites approuvées (HSE/atelier).
    iot_telemetry_enabled: bool = False
    iot_future_tolerance_seconds: int = Field(default=30, ge=0, le=300)
    iot_maximum_age_seconds: int = Field(default=3600, ge=60, le=604800)
    iot_review_min_pressure_kpa: float | None = None
    iot_review_max_pressure_kpa: float | None = None
    iot_review_max_temperature_c: float | None = None
    idempotency_ttl: timedelta = Field(
        default=timedelta(days=7), ge=timedelta(hours=1), le=timedelta(days=30)
    )
    login_max_failures: int = 5
    # Par adresse IP : seuil plus haut (plusieurs utilisateurs d'un site derrière un même NAT).
    login_ip_max_failures: int = 50
    login_lockout_duration: timedelta = timedelta(minutes=15)
    password_min_length: int = 12
    password_max_length: int = 128
    expiry_warning_days: int = 30  # EXPIRY_WARNING_DAYS (Q21, valeur de développement)
    page_size_default: int = 50
    page_size_max: int = 200
    blocking_list_max: int = 20
    # Affectations (D-13, US-1.22/1.23) : valeurs de développement à arbitrer (Q21, Q22).
    assignment_backdate_tolerance: timedelta = timedelta(minutes=15)
    # Événements de mission saisis hors ligne (décision du 18 novembre 2026) : marqués MOBILE (différés).
    mission_offline_backdate_tolerance: timedelta = timedelta(hours=12)
    assignment_end_future_tolerance: timedelta = timedelta(minutes=5)
    clock_skew_tolerance: timedelta = timedelta(minutes=5)
    # Statut de sécurité (immobilisation, atelier, suspension…) d'une ressource affectée (D-41) :
    #   block : refusé tant qu'une affectation est ouverte (D-11 d'origine) ;
    #   flag  : accepté, l'affectation reste ouverte et apparaît non conforme (défaut : la sécurité prime) ;
    #   close : accepté, les affectations ouvertes sont clôturées ou annulées automatiquement (audité).
    assignment_safety_policy: Literal["block", "flag", "close"] = "flag"
    # Horizon de planification (SEC1C-03) : valeur de développement, à arbitrer avec l'exploitation (C-11).
    assignment_max_horizon: timedelta = timedelta(days=31)
    # Filtre de conformité calculé en mémoire au lot 1 (D-12) : plafond des affectations actives évaluées.
    compliance_scan_max: int = 2000
    # Dispatch (lot 2b, PLAN_LOT2 §7) : valeurs de développement à valider avec l'exploitation.
    weighing_backdate_tolerance: timedelta = timedelta(days=7)  # saisie de tickets papier
    weighing_correction_backdate_tolerance: timedelta = timedelta(days=92)  # revue L2B-R-12
    payload_alert_percent: int = Field(default=110, ge=100, le=200)  # RM-076, à valider (HSE)
    mission_max_rotations: int = Field(default=100, ge=1, le=1000)  # revue L2A-R-04
    rotation_min_cycle: timedelta = timedelta(minutes=5)  # en deçà : cycle suspect (indicateurs)
    # D4-B (décision F3 du 31-12) : réouverture d'une mission terminée admise jusqu'à 72 h après sa fin.
    mission_reopen_window: timedelta = timedelta(hours=72)
    indicators_max_period: timedelta = timedelta(days=92)
    # Compteurs (lot 2c, RM-101, RM-103) : valeurs de développement à valider avec l'atelier.
    meter_backdate_tolerance: timedelta = timedelta(days=7)
    # Saisies terrain différées (outbox, 7 jours de rétention) : heure du constat acceptée dans ce délai.
    field_backdate_tolerance: timedelta = timedelta(days=7)
    # Plafond des catégories propres au tenant ; les catégories du catalogue ont le leur (D-43).
    meter_max_kmh: int = Field(default=120, ge=10, le=300)
    # Documents des véhicules (D-42) : alerte d'échéance, document exigé jamais saisi (avertissement le
    # temps de saisir le parc, puis blocage), délai pour retirer un document saisi par erreur (L2C-R-01).
    document_warning_days: int = Field(default=45, ge=1, le=365)
    required_documents_policy: Literal["warn", "block"] = "warn"
    document_entry_error_window: timedelta = timedelta(hours=24)

    # Délai max d'attente d'un verrou : échec rapide (409/500) plutôt qu'un blocage indéfini.
    # D-DEL-09 : strictement positif (0 désactiverait le délai) et jamais au-delà du délai d'exécution.
    db_lock_timeout_ms: int = Field(default=5000, gt=0, le=DB_STATEMENT_TIMEOUT_MS)

    cookie_secure: bool = True
    allowed_origins: str = ""  # liste séparée par des virgules
    mail_capture_dir: str = "var/mail"
    mail_backend: Literal["capture", "smtp"] = "capture"
    mail_capture_ttl_seconds: int = Field(default=86400, ge=60, le=604800)
    # SMS des alertes GPS : aucun fournisseur payant branché (choix du client attendu) ; capture en recette.
    sms_backend: Literal["capture", "disabled"] = "disabled"
    sms_capture_dir: str = "var/sms"
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_sender: str = ""
    smtp_use_ssl: bool = False
    smtp_timeout_seconds: int = Field(default=10, ge=1, le=60)
    # Double authentification TOTP (C-03, SEC-04). Clé AES-256 (base64url, 32 octets) obligatoire en
    # recette et production ; dérivée du secret JWT en local/test uniquement (développement).
    mfa_encryption_key: SecretStr | None = Field(default=None, validation_alias="MF_MFA_ENCRYPTION_KEY")
    # Rotation (docs/ops/ROTATION_SECRETS.md) : ancienne clé, lue en secours le temps du rechiffrement
    # (`minefleet reseal-mfa-secrets --apply`) et tant que des codes de récupération en dépendent.
    mfa_encryption_key_previous: SecretStr | None = Field(
        default=None, validation_alias="MF_MFA_ENCRYPTION_KEY_PREVIOUS"
    )
    # Clé HMAC des compteurs de limitation d'authentification (rate-limiting partagé PostgreSQL).
    # Dédiée du secret JWT : une rotation de l'un n'invalide pas le service de l'autre. Obligatoire en
    # recette et production ; dérivée du secret JWT en local/test/ci uniquement (développement).
    rate_limit_key: SecretStr | None = Field(default=None, validation_alias="MF_RATE_LIMIT_KEY")
    # « enroll » : un rôle concerné sans second facteur n'accède qu'à son compte jusqu'à l'enrôlement.
    mfa_enforcement: Literal["enroll", "off"] = "enroll"
    # D-41 : direction et responsable des opérations ajoutés (vision large des données) ; modifiable.
    mfa_required_roles: tuple[str, ...] = (
        "PLATFORM_ADMIN",
        "TENANT_ADMIN",
        "DIRECTION",
        "OPS_MANAGER",
        "HR",
        "FINANCE",
    )
    mfa_challenge_ttl: timedelta = timedelta(minutes=5)
    mfa_issuer: str = "MINEFLEET 360"
    # Private contract PDFs: disabled until a secured S3-compatible backend is provisioned.
    legal_malware_scan_enabled: bool = False
    legal_malware_scan_host: str = ""
    legal_malware_scan_port: int = Field(default=3310, ge=1, le=65535)
    legal_malware_scan_timeout: float = Field(default=10.0, gt=0, le=60)
    legal_object_storage_enabled: bool = False
    legal_object_storage_endpoint: str = ""
    legal_object_storage_bucket: str = ""
    legal_object_storage_access_key: SecretStr | None = None
    legal_object_storage_secret_key: SecretStr | None = None
    # Passerelle DSIG AI Gateway (P06-D) : facultative, coupée par défaut ; aucun écran n'en dépend.
    ai_gateway_enabled: bool = False
    ai_gateway_url: str = ""
    ai_gateway_api_key: SecretStr | None = None
    ai_gateway_timeout_seconds: float = Field(default=20.0, gt=0, le=60)
    platform_tenant_code: str = "mf-platform"
    # Codes d'espace refusés à la création d'un tenant client (MATRICE_RBAC §1.3).
    reserved_tenant_codes: tuple[str, ...] = ("mf-platform", "admin", "api", "platform", "support", "www")
    public_web_url: str = "http://localhost:5173"

    @field_validator(
        "iot_review_min_pressure_kpa",
        "iot_review_max_pressure_kpa",
        "iot_review_max_temperature_c",
        mode="before",
    )
    @classmethod
    def _empty_iot_limit_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("mfa_encryption_key_previous", mode="before")
    @classmethod
    def _empty_previous_key_is_none(cls, value: object) -> object:
        # Variable transmise vide par Compose hors rotation : aucune ancienne clé.
        return None if value in ("", None) else value

    @field_validator("jwt_secret")
    @classmethod
    def _jwt_secret_strength(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("MF_JWT_SECRET doit contenir au moins 32 caractères")
        return value

    @model_validator(mode="after")
    def _server_secrets_required(self) -> "Settings":
        if self.env in ("staging", "production") and self.mfa_encryption_key is None:
            raise ValueError("MF_MFA_ENCRYPTION_KEY est obligatoire en recette et en production")
        if self.env in ("staging", "production") and self.rate_limit_key is None:
            raise ValueError("MF_RATE_LIMIT_KEY est obligatoire en recette et en production")
        if self.rate_limit_key is not None and len(self.rate_limit_key.get_secret_value()) < 32:
            raise ValueError("MF_RATE_LIMIT_KEY doit contenir au moins 32 caractères")
        if self.mfa_encryption_key is not None:
            # Échec au démarrage plutôt qu'à la première connexion d'un utilisateur (revue MFA-R-07).
            raw = self.mfa_encryption_key.get_secret_value().strip()
            try:
                key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
            except (ValueError, binascii.Error) as exc:
                raise ValueError("MF_MFA_ENCRYPTION_KEY n'est pas du base64url valide") from exc
            if len(key) != 32:
                raise ValueError("MF_MFA_ENCRYPTION_KEY doit contenir 32 octets (AES-256)")
        if self.iot_telemetry_enabled:
            low, high, hot = (
                self.iot_review_min_pressure_kpa,
                self.iot_review_max_pressure_kpa,
                self.iot_review_max_temperature_c,
            )
            if low is None or high is None or hot is None:
                raise ValueError("L'ingestion IoT exige des seuils de revue approuvés (MF_IOT_REVIEW_*)")
            # Les comparaisons chaînées refusent aussi NaN et l'infini.
            if not 0 <= low < high <= 3000 or not -80 <= hot <= 350:
                raise ValueError("Seuils de revue IoT (MF_IOT_REVIEW_*) invalides")
        if self.ai_gateway_enabled:
            if not _is_private_or_https(self.ai_gateway_url):
                raise ValueError("MF_AI_GATEWAY_URL doit être en HTTPS, ou en HTTP vers un hôte privé")
            if self.ai_gateway_api_key is None or len(self.ai_gateway_api_key.get_secret_value()) < 32:
                raise ValueError("MF_AI_GATEWAY_API_KEY est obligatoire (32 caractères au moins)")
        if self.legal_malware_scan_enabled and not self.legal_malware_scan_host.strip():
            raise ValueError("Un hôte ClamAV privé est requis")
        if self.legal_object_storage_enabled:
            if not self.legal_object_storage_endpoint.startswith("https://"):
                raise ValueError("Le stockage documentaire exige un endpoint HTTPS")
            if not self.legal_object_storage_bucket or "/" in self.legal_object_storage_bucket:
                raise ValueError("Un bucket documentaire privé valide est requis")
            if not self.legal_object_storage_access_key or not self.legal_object_storage_secret_key:
                raise ValueError("Les identifiants du stockage documentaire sont requis")
        return self

    @property
    def rate_limit_hmac_key(self) -> bytes:
        """Clé HMAC des compteurs de limitation : dédiée si fournie, sinon secret JWT (dev)."""
        secret = self.rate_limit_key if self.rate_limit_key is not None else self.jwt_secret
        return secret.get_secret_value().encode()

    @property
    def allowed_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    def database_url(self, *, owner: bool = False) -> URL:
        if owner and self.owner_password is None:
            raise RuntimeError("MF_OWNER_PASSWORD requis pour les migrations (rôle mf_owner)")
        password = self.owner_password if owner and self.owner_password else self.app_password
        user = "mf_owner" if owner else "mf_app"
        return URL.create(
            drivername="postgresql+psycopg",
            username=user,
            password=password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

    @property
    def destructive_migrations_allowed(self) -> bool:
        return self.env in ("local", "test", "ci")


@lru_cache
def get_settings() -> Settings:
    return Settings()
