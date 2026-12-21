import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.audit.contracts import record
from app.authz.dependencies import Authorized, ClockDep, DbSession, Require, SettingsDep, load_grants
from app.authz.routing import SecuredRoute
from app.core.config import Settings
from app.core.db import new_session
from app.core.email import EmailMessage, EmailSender
from app.core.errors import AppError
from app.core.http import IfMatch, Page, Pagination, etag
from app.core.logging import security_logger
from app.core.request_context import RequestMeta, get_request_meta, set_request_meta
from app.identity import auth_service, mfa_service, service
from app.identity.auth_service import AuthLimiters, IssuedChallenge, IssuedSession
from app.identity.contracts import mfa_notice, revoke_sessions
from app.identity.models import AuthSession, UserAccount
from app.identity.schemas import (
    ChangePasswordRequest,
    GrantOut,
    LoginRequest,
    MeOut,
    MfaChallengeResponse,
    MfaCodeRequest,
    MfaDisableRequest,
    MfaRecoveryCodesOut,
    MfaSetupOut,
    MfaSetupRequest,
    MfaStatusOut,
    MfaVerifyRequest,
    PlatformLoginRequest,
    ResetRequest,
    RoleAssignmentCreate,
    RoleAssignmentOut,
    RoleOut,
    SessionOut,
    SessionsRevokedOut,
    SessionUser,
    TokenPasswordRequest,
    TokenResponse,
    UserInvite,
    UserOut,
    UserUpdate,
)
from app.organization.models import Tenant
from app.organization.router import EmailDep

REFRESH_COOKIE = "mf_refresh"
COOKIE_PATH = "/api/v1/auth"

auth_router = APIRouter(prefix="/auth", tags=["authentification"], route_class=SecuredRoute)
me_router = APIRouter(prefix="/me", tags=["mon compte"], route_class=SecuredRoute)
user_router = APIRouter(prefix="/users", tags=["utilisateurs"], route_class=SecuredRoute)
role_router = APIRouter(tags=["rôles"], route_class=SecuredRoute)


def get_limiters(request: Request) -> AuthLimiters:
    limiters: AuthLimiters = request.app.state.auth_limiters
    return limiters


LimitersDep = Annotated[AuthLimiters, Depends(get_limiters)]
RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]


def _check_origin(origin: str | None, settings: Settings) -> None:
    """Protection CSRF du seul point d'entrée à cookie (ADR-003) : SameSite=Strict + Origin autorisée."""
    if origin is not None and origin not in settings.allowed_origin_list:
        raise AppError("AUTH_REQUIRED")


def _token_response(
    issued: IssuedSession, response: Response, settings: Settings, clock: ClockDep
) -> TokenResponse:
    max_age = max(0, int((issued.session_expires_at - clock.now()).total_seconds()))
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_cookie,
        max_age=max_age,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=issued.access_token,
        expires_in=issued.expires_in,
        user=SessionUser(
            user_account_id=issued.user_id,
            display_name=issued.display_name,
            workspace_code=issued.workspace_code,
        ),
    )


def _login_response(
    issued: IssuedSession | IssuedChallenge, response: Response, settings: Settings, clock: ClockDep
) -> TokenResponse | MfaChallengeResponse:
    if isinstance(issued, IssuedChallenge):
        response.headers["Cache-Control"] = "no-store"
        return MfaChallengeResponse(mfa_token=issued.mfa_token, expires_in=issued.expires_in)
    return _token_response(issued, response, settings, clock)


def _clear_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE, path=COOKIE_PATH, httponly=True, secure=settings.cookie_secure, samesite="strict"
    )


# --- Routes publiques (public_routes de authz_matrix.yaml) -------------------------------------------


@auth_router.post("/login", response_model=TokenResponse | MfaChallengeResponse)
def login(
    body: LoginRequest,
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
    limiters: LimitersDep,
    response: Response,
) -> TokenResponse | MfaChallengeResponse:
    issued = auth_service.login(
        db,
        code=body.workspace_code,
        email=body.email,
        password=body.password,
        kind="CUSTOMER",
        clock=clock,
        settings=settings,
        limiters=limiters,
    )
    return _login_response(issued, response, settings, clock)


@auth_router.post("/platform/login", response_model=TokenResponse | MfaChallengeResponse)
def platform_login(
    body: PlatformLoginRequest,
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
    limiters: LimitersDep,
    response: Response,
) -> TokenResponse | MfaChallengeResponse:
    issued = auth_service.login(
        db,
        code=settings.platform_tenant_code,
        email=body.email,
        password=body.password,
        kind="PLATFORM",
        clock=clock,
        settings=settings,
        limiters=limiters,
    )
    return _login_response(issued, response, settings, clock)


@auth_router.post("/mfa/verify", response_model=TokenResponse)
def mfa_verify(
    body: MfaVerifyRequest,
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
    limiters: LimitersDep,
    response: Response,
) -> TokenResponse:
    """Seconde étape de connexion (C-03) : code TOTP ou code de récupération → session."""
    issued = mfa_service.verify_challenge(
        db, mfa_token=body.mfa_token, code=body.code, clock=clock, settings=settings, limiters=limiters
    )
    return _token_response(issued, response, settings, clock)


@auth_router.post("/refresh", response_model=TokenResponse)
def refresh(
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
    response: Response,
    refresh_cookie: RefreshCookie = None,
    origin: Annotated[str | None, Header()] = None,
) -> TokenResponse:
    _check_origin(origin, settings)
    issued = auth_service.refresh(db, raw_cookie=refresh_cookie, clock=clock, settings=settings)
    return _token_response(issued, response, settings, clock)


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
    response: Response,
    refresh_cookie: RefreshCookie = None,
    origin: Annotated[str | None, Header()] = None,
) -> None:
    _check_origin(origin, settings)
    auth_service.logout(db, raw_cookie=refresh_cookie, clock=clock)
    _clear_cookie(response, settings)


@auth_router.post("/invitations/accept", status_code=status.HTTP_204_NO_CONTENT)
def accept_invitation(
    body: TokenPasswordRequest, db: DbSession, clock: ClockDep, settings: SettingsDep, limiters: LimitersDep
) -> None:
    auth_service.accept_invitation(
        db, raw_token=body.token, password=body.password, clock=clock, settings=settings, limiters=limiters
    )


@auth_router.post("/password/reset-request", status_code=status.HTTP_202_ACCEPTED)
def password_reset_request(
    body: ResetRequest,
    background_tasks: BackgroundTasks,
    clock: ClockDep,
    settings: SettingsDep,
    limiters: LimitersDep,
    email: EmailDep,
) -> dict[str, str]:
    now = clock.now()
    auth_service.admit_password_reset(
        code=body.workspace_code, email=body.email, now=now, settings=settings, limiters=limiters
    )
    # Recherche du compte, jeton, audit et courriel après la réponse : même durée, compte existant ou non.
    background_tasks.add_task(
        _password_reset_after_response,
        body.workspace_code,
        body.email,
        now,
        settings,
        email,
        get_request_meta(),
    )
    return {"message_fr": "Si un compte correspond, un lien de réinitialisation a été envoyé."}


def _password_reset_after_response(
    code: str,
    address: str,
    now: datetime,
    settings: Settings,
    sender: EmailSender,
    meta: RequestMeta | None,
) -> None:
    """Session propre (celle de la requête est fermée) ; l'audit garde l'IP et l'identifiant de la requête."""
    set_request_meta(meta)
    try:
        with new_session() as db:
            message = auth_service.request_password_reset(
                db, code=code, email=address, now=now, settings=settings
            )
    except SQLAlchemyError:
        security_logger.error("password_reset_request_failed")
        return
    if message is not None:
        _deliver_quietly(sender, message)


def _deliver_quietly(sender: EmailSender, message: EmailMessage) -> None:
    """Envoi après réponse : une panne SMTP ne révèle rien et ne change pas la réponse (journalisée)."""
    try:
        sender.send(message)
    except (RuntimeError, OSError):
        security_logger.error("email_delivery_failed", extra={"kind": message.kind})


@auth_router.post("/password/reset-confirm", status_code=status.HTTP_204_NO_CONTENT)
def password_reset_confirm(
    body: TokenPasswordRequest, db: DbSession, clock: ClockDep, settings: SettingsDep, limiters: LimitersDep
) -> None:
    auth_service.confirm_password_reset(
        db, raw_token=body.token, password=body.password, clock=clock, settings=settings, limiters=limiters
    )


# --- Mon compte ---------------------------------------------------------------------------------------


@me_router.get("", response_model=MeOut)
def read_me(auth: Annotated[Authorized, Depends(Require("identity.user.update_self"))]) -> MeOut:
    user = auth.db.execute(
        select(UserAccount).where(UserAccount.user_account_id == auth.user_id)
    ).scalar_one()
    tenant = auth.db.execute(select(Tenant).where(Tenant.tenant_id == auth.tenant_id)).scalar_one()
    grants = load_grants(auth.db, auth.user_id, auth.clock)
    return MeOut(
        user_account_id=user.user_account_id,
        display_name=user.display_name,
        email=user.email,
        workspace_code=tenant.code,
        tenant_display_name=tenant.display_name,
        timezone=tenant.default_timezone,
        grants=[GrantOut(role_code=g.role_code, scope_type=g.scope_type, site_id=g.site_id) for g in grants],
        mfa_enabled=user.mfa_enabled,
        mfa_enrollment_required=auth.principal.mfa_enrollment_pending,
        is_demo=tenant.is_demo,
    )


# --- Double authentification (C-03) : gestion par l'utilisateur ----------------------------------------

SelfService = Annotated[Authorized, Depends(Require("identity.user.update_self"))]


@me_router.get("/mfa", response_model=MfaStatusOut)
def mfa_status(auth: SelfService, settings: SettingsDep) -> MfaStatusOut:
    return MfaStatusOut.model_validate(mfa_service.status(auth, settings))


@me_router.post("/mfa/setup", response_model=MfaSetupOut)
def mfa_setup(
    body: MfaSetupRequest, auth: SelfService, settings: SettingsDep, limiters: LimitersDep, response: Response
) -> MfaSetupOut:
    response.headers["Cache-Control"] = "no-store"
    return MfaSetupOut.model_validate(mfa_service.start_setup(auth, body.password, settings, limiters))


@me_router.post("/mfa/confirm", response_model=MfaRecoveryCodesOut)
def mfa_confirm(
    body: MfaCodeRequest,
    auth: SelfService,
    settings: SettingsDep,
    limiters: LimitersDep,
    response: Response,
    background_tasks: BackgroundTasks,
    email: EmailDep,
) -> MfaRecoveryCodesOut:
    response.headers["Cache-Control"] = "no-store"
    address = _own_email(auth)  # avant le commit du service : le contexte tenant (SET LOCAL) s'y perd
    codes = mfa_service.confirm_setup(auth, body.code, settings, limiters)
    background_tasks.add_task(_deliver_quietly, email, mfa_notice(address, "ENABLED"))
    return MfaRecoveryCodesOut(recovery_codes=codes)


@me_router.post("/mfa/recovery-codes", response_model=MfaRecoveryCodesOut)
def mfa_recovery_codes(
    body: MfaCodeRequest, auth: SelfService, settings: SettingsDep, limiters: LimitersDep, response: Response
) -> MfaRecoveryCodesOut:
    response.headers["Cache-Control"] = "no-store"
    return MfaRecoveryCodesOut(
        recovery_codes=mfa_service.regenerate_recovery(auth, body.code, settings, limiters)
    )


@me_router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT)
def mfa_disable(
    body: MfaDisableRequest,
    auth: SelfService,
    settings: SettingsDep,
    limiters: LimitersDep,
    background_tasks: BackgroundTasks,
    email: EmailDep,
) -> None:
    address = _own_email(auth)  # avant le commit du service : le contexte tenant (SET LOCAL) s'y perd
    mfa_service.disable(auth, body.password, body.code, settings, limiters)
    background_tasks.add_task(_deliver_quietly, email, mfa_notice(address, "DISABLED"))


def _own_email(auth: Authorized) -> str:
    return auth.db.execute(
        select(UserAccount.email).where(UserAccount.user_account_id == auth.user_id)
    ).scalar_one()


@me_router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordRequest,
    auth: Annotated[Authorized, Depends(Require("identity.user.update_self"))],
    settings: SettingsDep,
    limiters: LimitersDep,
) -> None:
    auth_service.change_own_password(
        auth.db,
        user_id=auth.user_id,
        session_id=auth.principal.session_id,
        current=body.current_password,
        new=body.new_password,
        clock=auth.clock,
        settings=settings,
        limiters=limiters,
    )


# --- Mes sessions (révocation volontaire, permissions identity.session.revoke_own/any implémentées) ---


def _session_out(session: AuthSession, current_session_id: uuid.UUID) -> SessionOut:
    return SessionOut(
        auth_session_id=session.auth_session_id,
        ip_address=str(session.ip_address) if session.ip_address is not None else None,
        user_agent=session.user_agent,
        amr=list(session.amr or []),
        created_at=session.created_at,
        last_seen_at=session.last_seen_at,
        expires_at=session.expires_at,
        is_current=session.auth_session_id == current_session_id,
    )


@me_router.get("/sessions", response_model=list[SessionOut])
def list_my_sessions(
    auth: Annotated[Authorized, Depends(Require("identity.session.revoke_own"))],
) -> list[SessionOut]:
    """Sessions actives de l'utilisateur, la plus récente d'abord ; la session courante est marquée."""
    rows = (
        auth.db.execute(
            select(AuthSession)
            .where(
                AuthSession.tenant_id == auth.tenant_id,
                AuthSession.user_account_id == auth.user_id,
                AuthSession.revoked_at.is_(None),
            )
            .order_by(AuthSession.last_seen_at.desc())
        )
        .scalars()
        .all()
    )
    return [_session_out(row, auth.principal.session_id) for row in rows]


@me_router.post("/sessions/revoke-others", response_model=SessionsRevokedOut)
def revoke_my_other_sessions(
    auth: Annotated[Authorized, Depends(Require("identity.session.revoke_own"))],
) -> SessionsRevokedOut:
    """Ferme toutes les autres sessions de l'utilisateur (présomption de session oubliée ou volée)."""
    count = revoke_sessions(
        auth.db,
        now=auth.clock.now(),
        reason="USER_REVOKED_OTHERS",
        user_id=auth.user_id,
        except_session=auth.principal.session_id,
    )
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action="user.revoke_own_session",
        entity_type="auth_session",
        actor_user_id=auth.user_id,
        after={"revoked": count, "scope": "others"},
    )
    auth.db.commit()
    return SessionsRevokedOut(revoked=count)


@me_router.post("/sessions/{session_id}/revoke", status_code=status.HTTP_204_NO_CONTENT)
def revoke_my_session(
    session_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.session.revoke_own"))],
) -> None:
    """Ferme une session précise ; une session étrangère ou déjà fermée est indiscernable (404)."""
    session = auth.db.execute(
        select(AuthSession).where(
            AuthSession.auth_session_id == session_id,
            AuthSession.tenant_id == auth.tenant_id,
            AuthSession.user_account_id == auth.user_id,
            AuthSession.revoked_at.is_(None),
        )
    ).scalar_one_or_none()
    if session is None:
        raise AppError("NOT_FOUND")
    session.revoked_at = auth.clock.now()
    session.revoked_reason = "USER_REVOKED"
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action="user.revoke_own_session",
        entity_type="auth_session",
        entity_id=session.auth_session_id,
        actor_user_id=auth.user_id,
        after={"revoked": 1, "scope": "one"},
    )
    auth.db.commit()


# --- Utilisateurs -------------------------------------------------------------------------------------


@user_router.get("", response_model=Page[UserOut], response_model_exclude_unset=True)
def list_users(
    auth: Annotated[Authorized, Depends(Require("identity.user.read"))],
    page: Pagination,
    status_filter: Annotated[Literal["INVITED", "ACTIVE", "DISABLED"] | None, Query(alias="status")] = None,
) -> Page[UserOut]:
    items, total = service.list_users(auth, page, status_filter)
    return Page(
        items=[service.user_out(u, auth.scope) for u in items],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@user_router.get("/{user_id}", response_model=UserOut, response_model_exclude_unset=True)
def get_user(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.user.read"))],
    response: Response,
) -> UserOut:
    user = service.get_user(auth, user_id)
    response.headers["ETag"] = etag(user.row_version)
    return service.user_out(user, auth.scope)


@user_router.post(
    "", status_code=status.HTTP_201_CREATED, response_model=UserOut, response_model_exclude_unset=True
)
def invite_user(
    body: UserInvite,
    auth: Annotated[Authorized, Depends(Require("identity.user.create"))],
    settings: SettingsDep,
    email: EmailDep,
) -> UserOut:
    user, message = service.invite_user(auth, body, settings)
    email.send(message)
    return service.user_out(user, auth.scope)


@user_router.post("/{user_id}/resend-invitation", status_code=status.HTTP_202_ACCEPTED)
def resend_invitation(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.user.create"))],
    settings: SettingsDep,
    email: EmailDep,
) -> dict[str, str]:
    email.send(service.resend_invitation(auth, user_id, settings))
    return {"message_fr": "Invitation renvoyée."}


@user_router.patch("/{user_id}", response_model=UserOut, response_model_exclude_unset=True)
def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    auth: Annotated[Authorized, Depends(Require("identity.user.update"))],
    version: IfMatch,
    response: Response,
) -> UserOut:
    user = service.update_user(auth, user_id, body, version)
    response.headers["ETag"] = etag(user.row_version)
    return service.user_out(user, auth.scope)


@user_router.post("/{user_id}/deactivate", response_model=UserOut, response_model_exclude_unset=True)
def deactivate_user(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.user.deactivate"))],
    version: IfMatch,
) -> UserOut:
    return service.user_out(service.change_user_status(auth, user_id, version, deactivate=True), auth.scope)


@user_router.post("/{user_id}/reactivate", response_model=UserOut, response_model_exclude_unset=True)
def reactivate_user(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.user.deactivate"))],
    version: IfMatch,
) -> UserOut:
    return service.user_out(service.change_user_status(auth, user_id, version, deactivate=False), auth.scope)


@user_router.post("/{user_id}/reset-mfa", response_model=UserOut, response_model_exclude_unset=True)
def reset_mfa(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.user.reset_mfa"))],
    version: IfMatch,
    response: Response,
    background_tasks: BackgroundTasks,
    email: EmailDep,
) -> UserOut:
    """Perte du second facteur : retrait par l'administrateur, sessions fermées, audité, cible prévenue."""
    user = mfa_service.admin_reset(auth, user_id, version)
    background_tasks.add_task(_deliver_quietly, email, mfa_notice(user.email, "RESET"))
    response.headers["ETag"] = etag(user.row_version)
    return service.user_out(user, auth.scope)


@user_router.post("/{user_id}/reset-credentials", status_code=status.HTTP_202_ACCEPTED)
def reset_credentials(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.user.reset_credentials"))],
    settings: SettingsDep,
    email: EmailDep,
) -> dict[str, str]:
    email.send(service.admin_reset_credentials(auth, user_id, settings))
    return {"message_fr": "Lien de réinitialisation envoyé."}


@user_router.post("/{user_id}/sessions/revoke", response_model=SessionsRevokedOut)
def revoke_user_sessions(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.session.revoke_any"))],
) -> SessionsRevokedOut:
    """Ferme toutes les sessions d'un utilisateur du tenant (404 indiscernable sinon)."""
    target = auth.db.execute(
        select(UserAccount.user_account_id).where(
            UserAccount.user_account_id == user_id,
            UserAccount.tenant_id == auth.tenant_id,
        )
    ).scalar_one_or_none()
    if target is None:
        raise AppError("NOT_FOUND")
    count = revoke_sessions(auth.db, now=auth.clock.now(), reason="ADMIN_REVOKED", user_id=user_id)
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action="user.revoke_user_sessions",
        entity_type="user_account",
        entity_id=user_id,
        actor_user_id=auth.user_id,
        after={"revoked": count},
    )
    auth.db.commit()
    return SessionsRevokedOut(revoked=count)


# --- Rôles et attributions ----------------------------------------------------------------------------


@role_router.get("/roles", response_model=list[RoleOut])
def list_roles(auth: Annotated[Authorized, Depends(Require("identity.role.read"))]) -> list[RoleOut]:
    return service.list_roles(auth)


@role_router.get("/role-assignments", response_model=Page[RoleAssignmentOut])
def list_assignments(
    auth: Annotated[Authorized, Depends(Require("identity.role_assignment.read"))],
    page: Pagination,
    user_id: uuid.UUID | None = None,
    include_revoked: bool = False,
) -> Page[RoleAssignmentOut]:
    items, total = service.list_assignments(auth, page, user_id, include_revoked)
    return Page(
        items=[RoleAssignmentOut.model_validate(a, from_attributes=True) for a in items],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@role_router.post("/role-assignments", status_code=status.HTTP_201_CREATED, response_model=RoleAssignmentOut)
def create_assignment(
    body: RoleAssignmentCreate,
    auth: Annotated[Authorized, Depends(Require("identity.role_assignment.create"))],
    response: Response,
) -> RoleAssignmentOut:
    assignment = service.create_assignment(auth, body)
    response.headers["ETag"] = etag(assignment.row_version)
    return RoleAssignmentOut.model_validate(assignment, from_attributes=True)


@role_router.post("/role-assignments/{assignment_id}/revoke", response_model=RoleAssignmentOut)
def revoke_assignment(
    assignment_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("identity.role_assignment.revoke"))],
    version: IfMatch,
) -> RoleAssignmentOut:
    return RoleAssignmentOut.model_validate(
        service.revoke_assignment(auth, assignment_id, version), from_attributes=True
    )
