"""Titulaires d'une permission sur un site : règle unique pour désigner le responsable d'un traitement.

La règle passe par `evaluate` et la matrice : elle ne peut pas diverger de celle qui autorisera ensuite la
personne à agir.
"""

from collections.abc import Collection
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.authz.dependencies import Authorized, active_assignment
from app.authz.matrix import load_matrix
from app.authz.principal import Grant, Principal, evaluate
from app.identity.models import UserAccount, UserRoleAssignment


class PermissionHolder(BaseModel):
    user_account_id: UUID
    display_name: str


def permission_holders(
    auth: Authorized, permission: str, site_id: UUID, user_ids: Collection[UUID] | None = None
) -> list[PermissionHolder]:
    """Comptes actifs détenant `permission` sur le site, par nom ; restreints à `user_ids` si fourni."""
    query = (
        select(
            UserAccount.user_account_id,
            UserAccount.display_name,
            UserRoleAssignment.role_code,
            UserRoleAssignment.scope_type,
            UserRoleAssignment.site_id,
        )
        .join(UserRoleAssignment, UserRoleAssignment.user_account_id == UserAccount.user_account_id)
        .where(
            UserAccount.tenant_id == auth.tenant_id,
            UserAccount.status == "ACTIVE",
            UserAccount.anonymized_at.is_(None),
            UserRoleAssignment.tenant_id == auth.tenant_id,
            # Préfiltre de volume seulement : `evaluate` reste seul juge de la portée.
            UserRoleAssignment.role_code.in_(load_matrix().permissions[permission].grants),
            *active_assignment(auth.clock.now()),
        )
        .order_by(UserAccount.display_name, UserAccount.user_account_id)
    )
    if user_ids is not None:
        query = query.where(UserAccount.user_account_id.in_(user_ids))
    names: dict[UUID, str] = {}
    grants: dict[UUID, list[Grant]] = {}
    for row in auth.db.execute(query):
        names[row.user_account_id] = row.display_name
        grants.setdefault(row.user_account_id, []).append(Grant(row.role_code, row.scope_type, row.site_id))
    eligible: list[PermissionHolder] = []
    for user_id, name in names.items():
        scope = evaluate(
            Principal(
                user_id=user_id,
                tenant_id=auth.tenant_id,
                tenant_kind=auth.principal.tenant_kind,
                session_id=auth.principal.session_id,
                grants=tuple(grants[user_id]),
            ),
            permission,
        )
        if scope is not None and scope.covers_site(site_id):
            eligible.append(PermissionHolder(user_account_id=user_id, display_name=name))
    return eligible
