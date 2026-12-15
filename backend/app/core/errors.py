"""Catalogue unique des codes d'erreur (D-05, D-26) et traduction en réponses HTTP normalisées.

Corps : {code, message_fr, details, request_id} (USER_STORIES CT-3). Aucun détail technique exposé.
"""

import logging
import traceback
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import get_request_id

logger = logging.getLogger("minefleet.errors")


@dataclass(frozen=True)
class ErrorDef:
    status: int
    message_fr: str


CATALOG: dict[str, ErrorDef] = {
    # 401
    "AUTH_REQUIRED": ErrorDef(401, "Authentification requise."),
    "INVALID_CREDENTIALS": ErrorDef(401, "Identifiants invalides."),
    "MFA_CODE_INVALID": ErrorDef(401, "Code de vérification invalide ou expiré."),
    # 403
    "WORK_ORDER_NOT_ASSIGNEE": ErrorDef(
        403, "Seul le mécanicien assigné ou le chef d'atelier peut agir sur cette intervention."
    ),
    "HSE_NOT_REPORTER": ErrorDef(
        403, "Seul le déclarant de l'incident ou un responsable HSE du site peut y joindre des photos."
    ),
    "IOT_REVIEW_NOT_ASSIGNEE": ErrorDef(
        403, "Seul l'affectataire de l'anomalie peut déclarer sa prise en compte."
    ),
    "HSE_NOT_ACTION_OWNER": ErrorDef(403, "Seul le responsable de l'action peut la déclarer réalisée."),
    "PERMISSION_DENIED": ErrorDef(403, "Vous n'avez pas l'autorisation d'effectuer cette action."),
    "MFA_ENROLLMENT_REQUIRED": ErrorDef(
        403, "Configurez la double authentification de votre compte avant de continuer."
    ),
    # 404
    "NOT_FOUND": ErrorDef(404, "Ressource introuvable."),
    # 405 (méthode non prise en charge sur une route existante)
    "METHOD_NOT_ALLOWED": ErrorDef(405, "Méthode non autorisée."),
    # 409
    "VERSION_CONFLICT": ErrorDef(409, "La ressource a été modifiée entre-temps. Rechargez puis réessayez."),
    "MFA_ALREADY_ENABLED": ErrorDef(409, "La double authentification est déjà activée."),
    "MFA_NOT_ENABLED": ErrorDef(409, "La double authentification n'est pas activée."),
    "DUPLICATE_WORKSPACE_CODE": ErrorDef(409, "Ce code d'espace de travail est déjà utilisé."),
    "DUPLICATE_TENANT_NAME": ErrorDef(409, "Un tenant porte déjà ce nom."),
    "DUPLICATE_SITE_CODE": ErrorDef(409, "Un site porte déjà ce code."),
    "DUPLICATE_EMAIL": ErrorDef(409, "Un utilisateur utilise déjà cette adresse e-mail."),
    "DUPLICATE_ROLE_ASSIGNMENT": ErrorDef(409, "Cette attribution de rôle existe déjà."),
    "LAST_TENANT_ADMIN": ErrorDef(409, "Le dernier administrateur actif du tenant ne peut pas être retiré."),
    "SITE_HAS_ACTIVE_RESOURCES": ErrorDef(409, "Le site possède encore des ressources actives."),
    "STATE_TRANSITION_INVALID": ErrorDef(409, "Cette action n'est pas possible dans l'état actuel."),
    "CONFLICT": ErrorDef(409, "Conflit avec l'état actuel des données."),
    "IOT_REVIEW_NOT_ACKNOWLEDGED": ErrorDef(
        409, "La clôture exige la prise en compte préalable par l'affectataire en cours."
    ),
    "DUPLICATE_PLAN_CODE": ErrorDef(409, "Un plan SaaS porte déjà ce code."),
    "DUPLICATE_FLEET_NUMBER": ErrorDef(
        409, "Ce numéro de parc est déjà utilisé (y compris par un véhicule réformé)."
    ),
    "DUPLICATE_REGISTRATION": ErrorDef(409, "Cette immatriculation est déjà utilisée."),
    "DUPLICATE_SERIAL_NUMBER": ErrorDef(409, "Ce numéro de série est déjà enregistré pour cette marque."),
    "DUPLICATE_EMPLOYEE_NUMBER": ErrorDef(409, "Ce matricule est déjà utilisé."),
    "DUPLICATE_LICENSE": ErrorDef(409, "Ce permis est déjà enregistré pour ce conducteur."),
    "DUPLICATE_QUALIFICATION": ErrorDef(409, "Une habilitation valide se chevauche déjà sur cette période."),
    "OPEN_ASSIGNMENTS_EXIST": ErrorDef(
        409, "Des affectations planifiées ou actives doivent d'abord être clôturées."
    ),
    "VEHICLE_ASSIGNMENT_OVERLAP": ErrorDef(409, "Le véhicule est déjà affecté sur cette période."),
    "DRIVER_ASSIGNMENT_OVERLAP": ErrorDef(409, "Le conducteur est déjà affecté sur cette période."),
    "ASSIGNMENT_STATE_INVALID": ErrorDef(
        409, "Cette action n'est pas possible dans l'état de l'affectation."
    ),
    "MISSION_STATE_INVALID": ErrorDef(
        409, "Cette étape n'est pas possible dans l'état actuel de la mission."
    ),
    "VEHICLE_ON_MISSION": ErrorDef(409, "Le véhicule est déjà en cours de mission."),
    "DRIVER_ON_MISSION": ErrorDef(409, "Le conducteur est déjà en cours de mission."),
    "DUPLICATE_LOCATION_CODE": ErrorDef(409, "Un lieu de ce site porte déjà ce code."),
    "DUPLICATE_MATERIAL_CODE": ErrorDef(409, "Une matière porte déjà ce code."),
    "DUPLICATE_SUBCONTRACTOR_CODE": ErrorDef(409, "Un sous-traitant porte déjà ce code."),
    "DUPLICATE_TICKET_NUMBER": ErrorDef(409, "Ce numéro de ticket existe déjà pour ce pont-bascule."),
    "ROTATION_ALREADY_WEIGHED": ErrorDef(409, "Cette rotation a déjà une pesée : corrigez-la plutôt."),
    "ROTATION_NOT_WEIGHABLE": ErrorDef(409, "Seule une rotation chargée et non abandonnée peut être pesée."),
    "WEIGHING_STATE_INVALID": ErrorDef(409, "Cette action n'est pas possible dans l'état de la pesée."),
    "WORK_ORDER_STATE_INVALID": ErrorDef(
        409, "Cette action n'est pas possible dans l'état actuel de l'ordre de travail."
    ),
    "HSE_INCIDENT_STATE_INVALID": ErrorDef(
        409, "Cette action n'est pas possible dans l'état actuel de l'incident."
    ),
    "HSE_ACTION_STATE_INVALID": ErrorDef(
        409, "Cette action n'est pas possible dans l'état actuel de l'action corrective."
    ),
    "HSE_ACTIONS_PENDING": ErrorDef(
        409, "Des actions correctives restent à réaliser ou à vérifier (ou à annuler) avant cette étape."
    ),
    "DUPLICATE_GEOFENCE_CODE": ErrorDef(409, "Une zone de ce site porte déjà ce code."),
    "TYRE_STATE_INVALID": ErrorDef(409, "Cette action n'est pas possible dans l'état actuel du pneu."),
    "WHEEL_BINDING_OPEN": ErrorDef(
        409,
        "Un capteur de roue est encore associé : clôturez cette association avant de changer de site.",
    ),
    "TYRE_POSITION_OCCUPIED": ErrorDef(
        409, "Cette position de l'engin porte déjà un pneu : démontez-le d'abord."
    ),
    "DUPLICATE_TYRE_SERIAL": ErrorDef(409, "Un pneu de cette marque porte déjà ce numéro de série."),
    "FUEL_INTERVAL_NOT_ANOMALOUS": ErrorDef(
        409, "Cet intervalle de pompe est dans les tolérances configurées et ne peut pas ouvrir de dossier."
    ),
    "IDEMPOTENCY_IN_PROGRESS": ErrorDef(
        409, "Cette opération est déjà en cours de traitement. Réessayez dans quelques instants."
    ),
    "EVIDENCE_STALE": ErrorDef(
        409,
        "Les preuves de ce rapport ne correspondent plus à l'état actuel du réseau : refaites un relevé.",
    ),
    # 422
    "VALIDATION_ERROR": ErrorDef(422, "Les données envoyées sont invalides."),
    "IF_MATCH_REQUIRED": ErrorDef(422, "L'en-tête If-Match est obligatoire pour une modification."),
    "PLAN_RETIRED": ErrorDef(422, "Ce plan SaaS est retiré du catalogue et ne peut plus être modifié."),
    "PLAN_NOT_ACTIVE": ErrorDef(422, "Ce plan SaaS n'est pas actif : il ne peut pas être souscrit."),
    "PLAN_NOT_PRICED": ErrorDef(422, "Ce plan SaaS n'a pas de tarif : fournissez les lignes de la facture."),
    "QUOTA_EXCEEDED": ErrorDef(
        422,
        "La limite de votre formule est atteinte : changez de formule ou libérez de la place.",
    ),
    "SUBSCRIPTION_CANCELLED": ErrorDef(
        422, "L'abonnement visé est annulé : aucune facture ne peut y être rattachée."
    ),
    "INVOICE_LINES_REQUIRED": ErrorDef(
        422, "Une facture exige au moins une ligne : fournissez les lignes ou un abonnement à un plan tarifé."
    ),
    "REFERENCE_NOT_FOUND": ErrorDef(422, "Une ressource référencée est introuvable."),
    "SELF_ROLE_CHANGE_FORBIDDEN": ErrorDef(
        422, "Vous ne pouvez pas modifier vos propres droits ni désactiver votre propre compte."
    ),
    "ROLE_NOT_ASSIGNABLE": ErrorDef(422, "Ce rôle ne peut pas être attribué."),
    "MFA_REQUIRED_FOR_ROLE": ErrorDef(422, "La double authentification est obligatoire pour vos rôles."),
    "MFA_SETUP_EXPIRED": ErrorDef(422, "La configuration a expiré : recommencez l'enrôlement."),
    "SCOPE_NOT_ALLOWED_FOR_ROLE": ErrorDef(422, "Cette portée n'est pas autorisée pour ce rôle."),
    "PASSWORD_POLICY_VIOLATION": ErrorDef(422, "Le mot de passe ne respecte pas la politique de sécurité."),
    "TOKEN_INVALID": ErrorDef(422, "Ce lien est invalide ou a expiré."),
    "TENANT_CODE_RESERVED": ErrorDef(422, "Ce code d'espace de travail est réservé."),
    "VEHICLE_STATUS_TRANSITION_INVALID": ErrorDef(
        422, "Ce changement de statut du véhicule n'est pas autorisé."
    ),
    "STATUS_REASON_REQUIRED": ErrorDef(422, "Un motif est obligatoire pour ce statut."),
    "OBJECTIVE_RETROACTIVE": ErrorDef(
        422, "Un objectif ne s'applique pas au passé : choisissez une date d'effet à venir, ou immédiate."
    ),
    "OBJECTIVE_UNIT_INVALID": ErrorDef(
        422, "L'unité ne correspond pas à la définition de l'indicateur (devise en code ISO pour un coût)."
    ),
    "MECHANIC_NOT_ELIGIBLE": ErrorDef(
        422, "Cette personne n'est pas mécanicien ou chef d'atelier sur le site du véhicule."
    ),
    "SELF_RELEASE_FORBIDDEN": ErrorDef(
        422,
        "La remise en service doit être validée par une autre personne que le mécanicien de l'intervention.",
    ),
    "SELF_APPROVAL_FORBIDDEN": ErrorDef(
        422, "Cette action doit être validée par une autre personne que son auteur."
    ),
    "PREVENTIVE_SELF_APPROVAL_FORBIDDEN": ErrorDef(
        422, "Le dernier entretien déclaré doit être approuvé par une autre personne que le déclarant."
    ),
    "PREVENTIVE_DECLARATION_PENDING": ErrorDef(
        409, "Une déclaration du dernier entretien attend déjà une décision pour cet engin et ce plan."
    ),
    "HSE_SELF_CLOSURE_FORBIDDEN": ErrorDef(
        422, "L'incident doit être clôturé par une autre personne que celle qui l'a déclaré."
    ),
    "HSE_SELF_VERIFICATION_FORBIDDEN": ErrorDef(
        422, "L'efficacité d'une action doit être vérifiée par une autre personne que celle qui l'a réalisée."
    ),
    "HSE_CORRECTIVE_ACTION_REQUIRED": ErrorDef(
        422, "Un incident grave ne peut être clôturé sans au moins une action corrective vérifiée."
    ),
    "HSE_NO_NONCONFORMITY": ErrorDef(
        422, "Cette inspection ne comporte aucune non-conformité : aucune action corrective à créer."
    ),
    "HSE_OWNER_NOT_ELIGIBLE": ErrorDef(
        422, "Cette personne ne peut pas porter d'action corrective sur le site de l'incident."
    ),
    "GEOFENCE_INVALID": ErrorDef(
        422, "Le polygone de la zone est invalide (auto-intersection) ou de surface invraisemblable."
    ),
    "TYRE_METER_DECREASED": ErrorDef(
        422, "Le relevé de compteur est inférieur à celui du montage du pneu sur cet engin."
    ),
    "TYRE_CURRENCY_MISMATCH": ErrorDef(
        422, "La devise doit être celle du coût d'achat du pneu (pas d'agrégat multidevise sans conversion)."
    ),
    "IDEMPOTENCY_KEY_REUSED": ErrorDef(
        422, "Cette clé de synchronisation a déjà été utilisée pour une autre opération."
    ),
    # D-29 : un seul code d'inéligibilité, `details.reasons[]` liste tous les motifs.
    "ASSIGNMENT_NOT_ELIGIBLE": ErrorDef(422, "L'affectation ne respecte pas les conditions d'éligibilité."),
    "END_BEFORE_START": ErrorDef(422, "La fin doit être postérieure au début."),
    "MISSION_NOT_ELIGIBLE": ErrorDef(
        422, "Étape impossible : l'affectation n'est pas active ou n'est pas conforme."
    ),
    "END_IN_FUTURE": ErrorDef(422, "La date de fin ne peut pas être dans le futur."),
    "END_BACKDATED": ErrorDef(
        422, "La fin ne peut pas être antérieure à maintenant, sauf à la date de fin prévue."
    ),
    # staging-reset (issue #532) : refus fermés du mécanisme d'effacement d'un STAGING (usage CLI,
    # jamais exposés par HTTP ; statut indicatif 422).
    "STAGING_RESET_UNCLASSIFIED": ErrorDef(
        422, "Table de schéma non classée : mise à jour explicite de la classification requise."
    ),
    "STAGING_RESET_CONFIRMATION_MISMATCH": ErrorDef(
        422, "Code de confirmation absent ou incohérent avec la cible et son volume."
    ),
    "STAGING_RESET_PROGRESS_STALLED": ErrorDef(
        422, "Effacement bloqué : des lignes survivent après épuisement des passes (cycle FK imprévu)."
    ),
    "STAGING_RESET_KEEP_MODIFIED": ErrorDef(
        422, "Invariant violé : une table conservée ou la version de schéma a changé pendant l'effacement."
    ),
    # 503
    "SERVICE_BUSY": ErrorDef(503, "Service momentanément occupé. Réessayez dans quelques instants."),
    # 429
    "RATE_LIMITED": ErrorDef(429, "Trop de tentatives. Réessayez plus tard."),
    # 500
    "INTERNAL_ERROR": ErrorDef(500, "Erreur interne. Si le problème persiste, contactez le support."),
}

# Contraintes de base → code métier (MODELE_PHYSIQUE_LOT1 §7). Messages sans révéler d'autre tenant.
CONSTRAINT_CODES: dict[str, str] = {
    "ck_sgf_valid": "GEOFENCE_INVALID",
    "ck_sgf_area": "GEOFENCE_INVALID",
    "uq_sgf_site_code": "DUPLICATE_GEOFENCE_CODE",
    "uq_mlr_scope_date": "CONFLICT",
    "uq_tyre_serial": "DUPLICATE_TYRE_SERIAL",
    "fk_iot_binding_open_vehicle_site": "WHEEL_BINDING_OPEN",
    "fk_iot_binding_open_sensor_site": "WHEEL_BINDING_OPEN",
    "fk_iot_binding_open_tyre_site": "WHEEL_BINDING_OPEN",
    "uq_tyre_mounted_position": "TYRE_POSITION_OCCUPIED",
    "uq_tenant_code": "DUPLICATE_WORKSPACE_CODE",
    "uq_tenant_legal_name_norm": "DUPLICATE_TENANT_NAME",
    "uq_site_tenant_code": "DUPLICATE_SITE_CODE",
    "uq_user_account_tenant_email": "DUPLICATE_EMAIL",
    "ex_ura_no_duplicate": "DUPLICATE_ROLE_ASSIGNMENT",
    "uq_vehicle_tenant_fleet_number": "DUPLICATE_FLEET_NUMBER",
    "uq_vehicle_tenant_registration": "DUPLICATE_REGISTRATION",
    "uq_vehicle_tenant_serial": "DUPLICATE_SERIAL_NUMBER",
    "uq_driver_tenant_employee": "DUPLICATE_EMPLOYEE_NUMBER",
    "uq_driver_license_issue": "DUPLICATE_LICENSE",
    "ex_dq_no_overlap": "DUPLICATE_QUALIFICATION",
    "ex_va_vehicle_no_overlap": "VEHICLE_ASSIGNMENT_OVERLAP",
    "ex_va_driver_no_overlap": "DRIVER_ASSIGNMENT_OVERLAP",
    "uq_mission_vehicle_running": "VEHICLE_ON_MISSION",
    "uq_mission_driver_running": "DRIVER_ON_MISSION",
    "uq_sl_site_code": "DUPLICATE_LOCATION_CODE",
    "uq_material_code": "DUPLICATE_MATERIAL_CODE",
    "uq_subcontractor_code": "DUPLICATE_SUBCONTRACTOR_CODE",
    "uq_me_client_event": "CONFLICT",
    "uq_wt_number": "DUPLICATE_TICKET_NUMBER",
    "uq_wt_live_number": "DUPLICATE_TICKET_NUMBER",
    "uq_wt_live_rotation": "ROTATION_ALREADY_WEIGHED",
    "uq_wt_replaces": "WEIGHING_STATE_INVALID",
    "uq_wtd_once": "WEIGHING_STATE_INVALID",
    "uq_mission_client_request": "CONFLICT",
    "uq_site_objective_version": "VERSION_CONFLICT",
}


class AppError(Exception):
    def __init__(
        self,
        code: str,
        details: Any = None,
        message_fr: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        if code not in CATALOG:
            raise ValueError(f"Code d'erreur hors catalogue : {code}")
        self.code = code
        self.status = CATALOG[code].status
        self.message_fr = message_fr or CATALOG[code].message_fr
        self.details = details
        self.headers = headers
        super().__init__(code)


def error_body(code: str, details: Any = None, message_fr: str | None = None) -> dict[str, Any]:
    return {
        "code": code,
        "message_fr": message_fr or CATALOG[code].message_fr,
        "details": details,
        "request_id": get_request_id(),
    }


def error_response(
    code: str,
    details: Any = None,
    message_fr: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    merged = dict(headers or {})
    if CATALOG[code].status == 401:
        merged.setdefault("WWW-Authenticate", "Bearer")
    return JSONResponse(
        status_code=CATALOG[code].status,
        content=error_body(code, details, message_fr),
        headers=merged or None,
    )


def _constraint_name(exc: DBAPIError) -> str | None:
    diag = getattr(exc.orig, "diag", None)
    name = getattr(diag, "constraint_name", None)
    return name if isinstance(name, str) else None


def map_integrity_error(exc: IntegrityError) -> AppError:
    sqlstate = getattr(exc.orig, "sqlstate", None)
    name = _constraint_name(exc)
    if name and name in CONSTRAINT_CODES:
        return AppError(CONSTRAINT_CODES[name])
    if sqlstate == "23503":
        return AppError("REFERENCE_NOT_FOUND")
    if sqlstate in ("23505", "23P01"):
        return AppError("CONFLICT")
    if sqlstate == "23514":
        logger.warning("check_constraint_violation", extra={"constraint": name})
        return AppError("VALIDATION_ERROR")  # nom de contrainte journalisé, jamais exposé (QA1B)
    raise exc


# D-DEL-09 : base momentanément inaccessible → 503 réessayable, même corps que le délai de requête (57014).
_BUSY_HEADERS = {"Retry-After": "2"}
# Seul chemin où SQLAlchemy enveloppe l'échec d'ouverture d'une connexion (Connection.__init__ → pool).
# Référencé par son objet code : un renommage dans une version future casse l'import, pas le tri en silence.
_CONNECT_FAILURE_CODE = vars(Connection)["_handle_dbapi_exception_noconnection"].__func__.__code__


def is_connection_failure(exc: DBAPIError) -> bool:
    """Connexion impossible à établir (refus, délai, base fermée), distinguée d'une erreur SQL ordinaire.

    Une connexion perdue pendant une instruction ou un COMMIT n'en fait pas partie : l'issue de l'écriture
    est alors incertaine, et elle reste en 500 plutôt que d'inviter le client à rejouer (Retry-After).
    """
    if not isinstance(exc, OperationalError) or exc.statement is not None:
        return False
    return any(frame.f_code is _CONNECT_FAILURE_CODE for frame, _ in traceback.walk_tb(exc.__traceback__))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return error_response(exc.code, exc.details, exc.message_fr, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"field": ".".join(str(p) for p in err.get("loc", ())[1:]), "type": err.get("type")}
            for err in exc.errors()
        ]
        return error_response("VALIDATION_ERROR", details)

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError) -> JSONResponse:
        try:
            mapped = map_integrity_error(exc)
        except IntegrityError:
            # Sans exc_info : le DETAIL PostgreSQL peut contenir des valeurs personnelles (SEC1B-01).
            logger.error(
                "integrity_error_unmapped",
                extra={"sqlstate": getattr(exc.orig, "sqlstate", None), "constraint": _constraint_name(exc)},
            )
            return error_response("INTERNAL_ERROR")
        return error_response(mapped.code, mapped.details)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return error_response("NOT_FOUND")
        if exc.status_code == 405:
            return error_response("METHOD_NOT_ALLOWED")
        logger.error("http_exception", extra={"status": exc.status_code})
        return error_response("INTERNAL_ERROR")

    @app.exception_handler(DBAPIError)
    async def _database(_: Request, exc: DBAPIError) -> JSONResponse:
        """Erreurs base hors intégrité : jamais de requête, paramètre ni DETAIL dans les logs (SEC1B-01)."""
        sqlstate = getattr(exc.orig, "sqlstate", None) or ""
        logger.error("database_error", extra={"sqlstate": sqlstate, "error_type": type(exc.orig).__name__})
        if isinstance(exc, DataError) or sqlstate.startswith("22"):  # données invalides (octet NUL…)
            return error_response("VALIDATION_ERROR")
        if sqlstate in ("40001", "40P01"):  # sérialisation, interblocage
            return error_response("CONFLICT")
        if sqlstate in ("MF003", "MF004"):  # gardes d'affectation (course contournant le contrôle applicatif)
            return error_response("CONFLICT")
        if sqlstate in ("55P03", "57014"):  # délai de verrou ou de requête dépassé
            return error_response("SERVICE_BUSY", headers=_BUSY_HEADERS)
        if is_connection_failure(exc):  # base injoignable, muette ou refusant la connexion (D-DEL-09)
            return error_response("SERVICE_BUSY", headers=_BUSY_HEADERS)
        return error_response("INTERNAL_ERROR")

    @app.exception_handler(PoolTimeoutError)
    async def _pool_exhausted(_: Request, exc: PoolTimeoutError) -> JSONResponse:
        """Pool saturé (aucune connexion libre avant pool_timeout) : 503 réessayable (D-DEL-09)."""
        logger.error("database_pool_exhausted", extra={"error_type": type(exc).__name__})
        return error_response("SERVICE_BUSY", headers=_BUSY_HEADERS)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", extra={"error_type": type(exc).__name__})
        return error_response("INTERNAL_ERROR")
