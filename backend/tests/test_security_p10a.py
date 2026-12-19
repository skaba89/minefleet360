"""P10-A — isolation RBAC/RLS : reproductions de défauts, élévation de privilèges, RLS réelle.

Complète le balayage généré par la matrice (tests/test_authz_matrix.py, section P10-A) :
- reproductions ciblées des défauts confirmés (portée de site, référence étrangère dans le corps) ;
- élévation de privilèges (rôle plateforme, rôle tenant par un rôle site, auto-escalade) ;
- RLS exercée avec le rôle applicatif réel `mf_app` sur TOUTES les tables tenant-scopées, et
  non-régression du catalogue (RLS activée et forcée, politiques fondées sur le tenant).
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.fleet.gps_contract import GpsPosition
from app.fleet.gps_future_quarantine import quarantine_future_position
from tests.conftest import API, Api, TenantFixture


def _etag(client: TestClient, url: str, headers: dict[str, str]) -> str:
    return client.get(url, headers=headers).headers["ETag"]


def _vehicle(client: TestClient, t: TenantFixture, site: str, fleet_number: str) -> str:
    category = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    resp = client.post(
        f"{API}/vehicles",
        headers=t.admin.headers,
        json={"site_id": str(t.sites[site]), "vehicle_category_id": category, "fleet_number": fleet_number},
    )
    assert resp.status_code == 201, resp.text
    vehicle_id: str = resp.json()["vehicle_id"]
    return vehicle_id


# --- Défaut 1 : quarantaine GPS sans contrôle de portée de site -----------------------------------------


def test_gps_quarantine_is_not_readable_or_discardable_from_another_site(
    client: TestClient, api: Api
) -> None:
    """Reproduction P10-A : un OPS_MANAGER de S2 lisait et rejetait la quarantaine GPS d'un véhicule de S1.

    Avant correction : GET → 200 avec les coordonnées et le traceur, discard → 200 (écriture). Attendu :
    404 indiscernable d'un véhicule inexistant, entrée inchangée, aucun audit.
    """
    t = api.tenant()
    vehicle = _vehicle(client, t, "S1", "PARC-Q1")
    ops_s1 = api.user(t, "OPS_MANAGER", "SITE", "S1")
    ops_s2 = api.user(t, "OPS_MANAGER", "SITE", "S2")
    received = datetime.now(UTC)
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        quarantine_future_position(
            db,
            tenant_id=t.tenant_id,
            site_id=t.sites["S1"],
            position=GpsPosition(
                vehicle_id=uuid.UUID(vehicle),
                device_id="TRACEUR-FICTIF-Q1",
                latitude=9.5,
                longitude=-13.7,
                recorded_at=received + timedelta(hours=2),
            ),
            received_at=received,
        )
        db.commit()
    url = f"{API}/vehicles/{vehicle}/gps/quarantine"
    own = client.get(url, headers=ops_s1.headers)
    assert own.status_code == 200 and len(own.json()) == 1, own.text  # témoin : l'entrée existe
    quarantine_id = own.json()[0]["quarantine_id"]

    foreign = client.get(url, headers=ops_s2.headers)
    missing = client.get(f"{API}/vehicles/{uuid.uuid4()}/gps/quarantine", headers=ops_s2.headers)
    assert foreign.status_code == missing.status_code == 404, foreign.text
    assert "TRACEUR-FICTIF-Q1" not in foreign.text

    before = client.get(f"{API}/audit-events", headers=t.admin.headers).json()["total"]
    discard = client.post(
        f"{url}/{quarantine_id}/discard", headers=ops_s2.headers, json={"reason": "Tentative hors site"}
    )
    assert discard.status_code == 404 and discard.json()["code"] == "NOT_FOUND", discard.text
    assert client.get(url, headers=ops_s1.headers).json()[0]["status"] == "PENDING"
    assert client.get(f"{API}/audit-events", headers=t.admin.headers).json()["total"] == before


# --- Défaut 2 : site étranger dans le corps (juridique) → 409 au lieu de 404 ---------------------------


@pytest.mark.parametrize("path", ["/legal-contracts", "/insurance-policies"])
def test_legal_foreign_or_unknown_site_in_body_is_404(client: TestClient, api: Api, path: str) -> None:
    """Reproduction P10-A : un rôle TENANT envoyant le site d'un autre tenant (ou un UUID inconnu) n'était
    arrêté que par la clé étrangère composite (409 CONFLICT). Attendu : 404 indiscernable, rien créé."""
    a, b = api.tenant(), api.tenant()
    body = {
        "/legal-contracts": {
            "reference": f"CTR-{uuid.uuid4().hex[:6]}",
            "title": "Contrat fictif",
            "contract_type": "SUPPLIER",
            "counterparty_name": "Contrepartie fictive",
        },
        "/insurance-policies": {
            "policy_number": f"POL-{uuid.uuid4().hex[:6]}",
            "insurer_name": "Assureur fictif",
            "coverage_type": "FLEET",
            "coverage_start": "2031-01-01",
            "coverage_end": "2031-12-31",
        },
    }[path]
    ops_b = api.user(b, "OPS_MANAGER")
    responses = [
        client.post(f"{API}{path}", headers=ops_b.headers, json={**body, "site_id": str(site)})
        for site in (a.sites["S1"], uuid.uuid4())
    ]
    for resp in responses:
        assert (resp.status_code, resp.json()["code"]) == (404, "NOT_FOUND"), resp.text
    assert {k: v for k, v in responses[0].json().items() if k != "request_id"} == {
        k: v for k, v in responses[1].json().items() if k != "request_id"
    }
    # Témoin : le même corps sur un site de B est accepté (le refus vient bien du site).
    own = client.post(f"{API}{path}", headers=ops_b.headers, json={**body, "site_id": str(b.sites["S1"])})
    assert own.status_code == 201, own.text


# --- Élévation de privilèges -----------------------------------------------------------------------------


def _assignments(client: TestClient, t: TenantFixture, user_id: uuid.UUID) -> list[dict[str, object]]:
    items: list[dict[str, object]] = client.get(
        f"{API}/role-assignments", headers=t.admin.headers, params={"user_id": str(user_id)}
    ).json()["items"]
    return items


def test_tenant_admin_cannot_grant_platform_admin_through_role_assignments(
    client: TestClient, api: Api
) -> None:
    """MATRICE_RBAC §4.2 : PLATFORM_ADMIN n'est attribuable ni à autrui ni à soi, quelle que soit
    la portée."""
    t = api.tenant()
    other = api.user(t, "AUDITOR")
    for target in (other.user_id, t.admin.user_id):
        for scope in ("PLATFORM", "TENANT"):
            resp = client.post(
                f"{API}/role-assignments",
                headers=t.admin.headers,
                json={"user_account_id": str(target), "role_code": "PLATFORM_ADMIN", "scope_type": scope},
            )
            expected = "SELF_ROLE_CHANGE_FORBIDDEN" if target == t.admin.user_id else "ROLE_NOT_ASSIGNABLE"
            assert (resp.status_code, resp.json()["code"]) == (422, expected), resp.text
    assert {a["role_code"] for a in _assignments(client, t, other.user_id)} == {"AUDITOR"}
    assert {a["role_code"] for a in _assignments(client, t, t.admin.user_id)} == {"TENANT_ADMIN"}
    # Le jeton du TENANT_ADMIN n'ouvre toujours aucune route plateforme.
    denied = client.get(f"{API}/platform/tenants", headers=t.admin.headers)
    assert (denied.status_code, denied.json()["code"]) == (403, "PERMISSION_DENIED")


SITE_ROLES = ("OPS_MANAGER", "DISPATCHER", "HR", "WORKSHOP_CHIEF", "HSE", "FINANCE", "FUEL_MANAGER")


@pytest.mark.parametrize("role", SITE_ROLES)
def test_site_scoped_role_cannot_grant_tenant_roles_or_create_accounts(
    client: TestClient, api: Api, role: str
) -> None:
    """Un rôle de portée SITE n'attribue aucun rôle (ni TENANT_ADMIN à lui-même, ni à autrui) : 403 audité."""
    t = api.tenant()
    actor = api.user(t, role, "SITE", "S1")
    victim = api.user(t, "AUDITOR")
    attempts = [
        client.post(
            f"{API}/role-assignments",
            headers=actor.headers,
            json={"user_account_id": str(target), "role_code": "TENANT_ADMIN", "scope_type": "TENANT"},
        )
        for target in (actor.user_id, victim.user_id)
    ]
    attempts.append(
        client.post(
            f"{API}/users",
            headers=actor.headers,
            json={
                "email": f"intrus.{uuid.uuid4().hex[:6]}@example.com",
                "display_name": "Nom-Test Intrus",
                "role_code": "TENANT_ADMIN",
                "scope_type": "TENANT",
            },
        )
    )
    own = _assignments(client, t, actor.user_id)[0]
    attempts.append(
        client.post(
            f"{API}/role-assignments/{own['user_role_assignment_id']}/revoke",
            headers={**actor.headers, "If-Match": f'"{own["row_version"]}"'},
        )
    )
    for resp in attempts:
        assert (resp.status_code, resp.json()["code"]) == (403, "PERMISSION_DENIED"), (role, resp.text)
    assert [(a["role_code"], a["scope_type"]) for a in _assignments(client, t, actor.user_id)] == [
        (role, "SITE")
    ]
    assert [a["role_code"] for a in _assignments(client, t, victim.user_id)] == ["AUDITOR"]


def test_no_self_escalation_through_me_or_own_account(client: TestClient, api: Api) -> None:
    """Aucun champ de rôle, de portée ou de tenant n'est accepté par les routes du compte courant."""
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER", "SITE", "S1")
    escalation = {"role_code": "TENANT_ADMIN", "scope_type": "TENANT", "tenant_id": str(uuid.uuid4())}
    # Aucune route d'écriture générique sur /me (seules des actions ciblées existent).
    for method in ("PATCH", "PUT", "POST"):
        resp = client.request(method, f"{API}/me", headers=ops.headers, json=escalation)
        assert resp.status_code == 405, (method, resp.text)
    password = client.post(
        f"{API}/me/password",
        headers=ops.headers,
        json={"current_password": "x", "new_password": "y", **escalation},
    )
    notifications = client.put(
        f"{API}/me/alert-notifications",
        headers=ops.headers,
        json={"email_enabled": False, "sms_enabled": False, **escalation},
    )
    for resp in (password, notifications):
        assert (resp.status_code, resp.json()["code"]) == (422, "VALIDATION_ERROR"), resp.text
    # Le TENANT_ADMIN ne modifie pas son propre rôle par la fiche utilisateur (champs inconnus refusés).
    url = f"{API}/users/{t.admin.user_id}"
    patched = client.patch(
        url,
        headers={**t.admin.headers, "If-Match": _etag(client, url, t.admin.headers)},
        json={"display_name": "Nom-Test", "role_code": "PLATFORM_ADMIN", "scope_type": "PLATFORM"},
    )
    assert (patched.status_code, patched.json()["code"]) == (422, "VALIDATION_ERROR"), patched.text
    me = client.get(f"{API}/me", headers=ops.headers).json()
    assert me["workspace_code"] == t.code
    assert [(g["role_code"], g["scope_type"]) for g in me["grants"]] == [("OPS_MANAGER", "SITE")]
    assert [(a["role_code"], a["scope_type"]) for a in _assignments(client, t, ops.user_id)] == [
        ("OPS_MANAGER", "SITE")
    ]
    assert {a["role_code"] for a in _assignments(client, t, t.admin.user_id)} == {"TENANT_ADMIN"}


def test_tenant_admin_cannot_target_users_or_sites_of_another_tenant(client: TestClient, api: Api) -> None:
    """Référence étrangère dans le corps d'une attribution de rôle : 422 REFERENCE_NOT_FOUND, rien créé."""
    a, b = api.tenant(), api.tenant()
    victim = api.user(a, "AUDITOR")
    local = api.user(b, "AUDITOR")
    foreign_user = client.post(
        f"{API}/role-assignments",
        headers=b.admin.headers,
        json={"user_account_id": str(victim.user_id), "role_code": "TENANT_ADMIN", "scope_type": "TENANT"},
    )
    foreign_site = client.post(
        f"{API}/role-assignments",
        headers=b.admin.headers,
        json={
            "user_account_id": str(local.user_id),
            "role_code": "OPS_MANAGER",
            "scope_type": "SITE",
            "site_id": str(a.sites["S1"]),
        },
    )
    for resp in (foreign_user, foreign_site):
        assert (resp.status_code, resp.json()["code"]) == (422, "REFERENCE_NOT_FOUND"), resp.text
    assert {x["role_code"] for x in _assignments(client, a, victim.user_id)} == {"AUDITOR"}
    assert {x["role_code"] for x in _assignments(client, b, local.user_id)} == {"AUDITOR"}


# --- RLS avec les vrais rôles PostgreSQL ----------------------------------------------------------------

# Tables portant tenant_id hors RLS applicative : AUCUNE. Toute exception future doit être ajoutée ici
# avec sa justification (et refusée en revue si elle expose des données métier).
RLS_EXEMPT_TABLES: dict[str, str] = {}

# Politiques dont l'expression ne se réduit pas à `tenant_id = app.current_tenant_id() [AND …]`.
POLICY_EXCEPTIONS: dict[tuple[str, str], str] = {
    ("tenant", "tenant_select"): "connexion : lecture du tenant par son code exact, ou contexte plateforme",
    ("tenant", "tenant_insert"): "création d'un tenant client par le seul contexte plateforme (D-07)",
    ("tenant", "tenant_update"): "suspension/réactivation par le contexte plateforme (D-07)",
    ("tenant", "monitor_owner_tenant_list"): (
        "P11-23 : liste des sociétés pour mf_owner seul (propriétaire de la table), sous le marqueur"
        " app.monitor_snapshot posé et retiré par monitor.snapshot() ; jamais attribuée à mf_app ni à PUBLIC"
    ),
}

# Vues lisibles par mf_app : seulement les catalogues PostGIS, sans donnée tenant.
VIEW_ALLOWLIST = {"public.geography_columns", "public.geometry_columns"}

# Data marts (P9-07, 0116 ; fait rotations P12-12, 0121) : vues ordinaires `security_invoker` (la RLS forcée
# des tables lues s'applique au rôle appelant), lecture seule ; vérifié ci-dessous et dans
# tests/test_data_marts.py et tests/test_mart_rotation.py.
INVOKER_VIEWS = {
    "public.mart_dim_site",
    "public.mart_dim_vehicle",
    "public.mart_dim_material",
    "public.mart_site_production_day",
    "public.mart_vehicle_fuel_day",
    "public.mart_vehicle_maintenance_day",
    "public.mart_rotation",  # P12-12, 0121
}

# Fonctions SECURITY DEFINER exécutables par mf_app (contournent la RLS) : limiteur d'authentification
# seulement, qui n'écrit que dans app.auth_failure_bucket (aucun tenant_id, aucune donnée métier).
SECURITY_DEFINER_ALLOWLIST = {"app.auth_limit", "app.auth_limit_reset"}

# Rôle de supervision (P11-23, migration 0118) : n'exécute que le relevé agrégé, ne lit ni n'écrit aucune
# table ou vue applicative, ni super-utilisateur ni BYPASSRLS.
MONITOR_ROLE = "mf_monitor"
MONITOR_SECURITY_DEFINER_ALLOWLIST = {"monitor.snapshot"}
# Relations lisibles par PUBLIC fournies par PostGIS (aucune donnée société).
POSTGIS_PUBLIC_RELATIONS = {"public.spatial_ref_sys", "public.geography_columns", "public.geometry_columns"}

TENANT_PREDICATE = "(tenant_id = app.current_tenant_id())"


@pytest.fixture(scope="module")
def app_engine() -> Engine:
    return create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)


@pytest.fixture(scope="module")
def owner_engine() -> Engine:
    return create_engine(get_settings().database_url(owner=True))


def _tenant_tables(conn: Connection) -> list[tuple[str, str, bool, bool, bool]]:
    rows = conn.execute(
        text(
            """
            SELECT n.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity, c.relispartition
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped
            WHERE c.relkind IN ('r', 'p')
              AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'
            ORDER BY 1, 2
            """
        )
    ).all()
    return [(r[0], r[1], r[2], r[3], r[4]) for r in rows]


def _readable_tenant_tables(conn: Connection) -> list[str]:
    return [
        f"{schema}.{name}"
        for schema, name, *_ in _tenant_tables(conn)
        if conn.execute(
            text("SELECT has_table_privilege(current_user, :t, 'SELECT')"), {"t": f"{schema}.{name}"}
        ).scalar_one()
    ]


def _expression_is_tenant_bound(expression: str) -> bool:
    """`tenant_id = app.current_tenant_id()` seul, ou conjoint de tête d'un AND sans OR."""
    if expression == TENANT_PREDICATE:
        return True
    return expression.startswith(f"({TENANT_PREDICATE} AND ") and " OR " not in expression.upper()


def test_rls_catalog_every_tenant_table_has_forced_rls_and_tenant_bound_policies(
    owner_engine: Engine,
) -> None:
    """Non-régression : une future table tenant-scopée sans RLS forcée ou sans politique tenant échoue ici.

    Plus strict que dbt40 (test_database.py) : tous les schémas, expression de CHAQUE politique vérifiée
    (une politique permissive `USING (true)` suffirait à annuler l'isolation), aucune politique PUBLIC.
    """
    problems: list[str] = []
    with owner_engine.connect() as conn:
        tables = _tenant_tables(conn)
        assert len(tables) >= 100  # garde-fou : la requête de catalogue voit bien le schéma métier
        for schema, name, rls, forced, partition in tables:
            qualified = f"{schema}.{name}"
            if qualified in RLS_EXEMPT_TABLES:
                continue
            if not (rls and forced):
                problems.append(f"{qualified}: RLS activée={rls} forcée={forced}")
            if partition:
                # Les partitions héritent de la politique du parent, à condition de ne jamais être
                # accessibles directement par le rôle applicatif.
                granted = conn.execute(
                    text(
                        "SELECT has_table_privilege('mf_app', :t, 'SELECT')"
                        " OR has_table_privilege('mf_app', :t, 'INSERT')"
                        " OR has_table_privilege('mf_app', :t, 'UPDATE')"
                        " OR has_table_privilege('mf_app', :t, 'DELETE')"
                    ),
                    {"t": qualified},
                ).scalar_one()
                if granted:
                    problems.append(f"{qualified}: partition accessible directement par mf_app")
                continue
            policies = conn.execute(
                text(
                    "SELECT policyname, roles::text[] AS roles, qual, with_check FROM pg_policies"
                    " WHERE schemaname = :s AND tablename = :t"
                ),
                {"s": schema, "t": name},
            ).all()
            app_policies = [p for p in policies if "mf_app" in p.roles or "public" in p.roles]
            if not app_policies:
                problems.append(f"{qualified}: aucune politique pour mf_app")
            for policy in policies:
                if "public" in policy.roles:
                    problems.append(f"{qualified}.{policy.policyname}: politique attribuée à PUBLIC")
                if (name, policy.policyname) in POLICY_EXCEPTIONS:
                    continue
                expressions = [e for e in (policy.qual, policy.with_check) if e is not None]
                if not expressions or not all(_expression_is_tenant_bound(e) for e in expressions):
                    problems.append(
                        f"{qualified}.{policy.policyname}: {policy.qual!r} / {policy.with_check!r}"
                    )
        exceptions_seen = {
            (r.tablename, r.policyname)
            for r in conn.execute(text("SELECT tablename, policyname FROM pg_policies"))
        }
    assert problems == []
    assert set(POLICY_EXCEPTIONS) <= exceptions_seen  # aucune exception orpheline


def test_rls_catalog_no_view_or_security_definer_bypass_for_app_role(owner_engine: Engine) -> None:
    """Une vue du propriétaire ou une fonction SECURITY DEFINER exécuterait sans la RLS du rôle appelant."""
    with owner_engine.connect() as conn:
        listed = conn.execute(
            text(
                "SELECT n.nspname, c.relname, c.relkind = 'v' AND 'security_invoker=true' = ANY("
                "COALESCE(c.reloptions, '{}')) AS invoker FROM pg_class c"
                " JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE c.relkind IN ('v', 'm') AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
                " AND has_table_privilege('mf_app', c.oid, 'SELECT')"
            )
        ).all()
        views = {f"{r[0]}.{r[1]}" for r in listed if f"{r[0]}.{r[1]}" not in INVOKER_VIEWS}
        invoker = {f"{r[0]}.{r[1]}" for r in listed if r[2]}
        definers = {
            f"{r[0]}.{r[1]}"
            for r in conn.execute(
                text(
                    "SELECT n.nspname, p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                    " WHERE p.prosecdef AND has_function_privilege('mf_app', p.oid, 'EXECUTE')"
                    " AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
                )
            )
        }
        roles = conn.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'mf_app'")
        ).one()
    assert views <= VIEW_ALLOWLIST
    # Une vue de data mart doit exister et s'exécuter sous l'identité de l'appelant (jamais matérialisée).
    assert INVOKER_VIEWS <= invoker
    assert definers == SECURITY_DEFINER_ALLOWLIST
    assert (roles.rolsuper, roles.rolbypassrls) == (False, False)


def test_rls_catalog_monitor_role_executes_only_the_aggregate_snapshot(owner_engine: Engine) -> None:
    """Assertion symétrique pour mf_monitor : seule fonction SECURITY DEFINER = le relevé, aucune relation."""
    with owner_engine.connect() as conn:
        definers = {
            f"{r[0]}.{r[1]}"
            for r in conn.execute(
                text(
                    "SELECT n.nspname, p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                    " WHERE p.prosecdef AND has_function_privilege(:r, p.oid, 'EXECUTE')"
                    " AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
                ),
                {"r": MONITOR_ROLE},
            )
        }
        relations = conn.execute(
            text(
                "SELECT n.nspname || '.' || c.relname,"
                " has_table_privilege(:r, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"
                " OR has_any_column_privilege(:r, c.oid, 'INSERT,UPDATE,REFERENCES') AS writable"
                " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')"
                " AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
                " AND n.nspname NOT LIKE 'pg_toast%'"
                " AND (has_table_privilege(:r, c.oid,"
                "                          'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"
                "      OR has_any_column_privilege(:r, c.oid, 'SELECT,INSERT,UPDATE,REFERENCES'))"
            ),
            {"r": MONITOR_ROLE},
        ).all()
        role = conn.execute(
            text(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication"
                " FROM pg_roles WHERE rolname = :r"
            ),
            {"r": MONITOR_ROLE},
        ).one()
        policies = conn.execute(
            text("SELECT count(*) FROM pg_policies WHERE :r = ANY(roles)"), {"r": MONITOR_ROLE}
        ).scalar_one()
    assert definers == MONITOR_SECURITY_DEFINER_ALLOWLIST
    assert {name for name, _ in relations} <= POSTGIS_PUBLIC_RELATIONS
    assert [name for name, writable in relations if writable] == []
    assert tuple(role) == (False, False, False, False, False)
    assert policies == 0


def _populate(client: TestClient, api: Api) -> TenantFixture:
    """Données métier fictives dans un tenant A (sites, comptes, véhicule, conducteur, HSE, carburant)."""
    a = api.tenant()
    hr = api.user(a, "HR")
    _vehicle(client, a, "S1", "PARC-RLS")
    category = client.get(f"{API}/vehicle-categories", headers=a.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    assert category
    driver = client.post(
        f"{API}/drivers",
        headers=hr.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "employee_number": "MAT-RLS",
            "last_name": "Nom-Test",
            "first_name": "R",
        },
    )
    assert driver.status_code == 201, driver.text
    tank = client.post(
        f"{API}/fuel/tanks",
        headers=a.admin.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "code": "CUVE-RLS",
            "fuel_type": "DIESEL",
            "capacity_liters": 1000,
        },
    )
    assert tank.status_code == 201, tank.text
    ops = api.user(a, "OPS_MANAGER")
    incident = client.post(
        f"{API}/hse/incidents",
        headers=ops.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "category": "NEAR_MISS",
            "severity": "LOW",
            "title": "Presque-accident fictif",
            "description": "Description fictive de l'événement observé.",
            "occurred_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        },
    )
    assert incident.status_code == 201, incident.text
    return a


def test_rls_app_role_sees_no_row_without_context_or_from_another_tenant(
    client: TestClient, api: Api, app_engine: Engine
) -> None:
    """Toutes les tables tenant-scopées lisibles par mf_app, en SQL brut (sans l'ORM ni les filtres) :
    sans contexte → 0 ligne ; contexte d'un tenant vide → aucune ligne d'un autre tenant."""
    a = _populate(client, api)
    empty = api.tenant(sites=())
    with app_engine.connect() as conn:
        tables = _readable_tenant_tables(conn)
        assert len(tables) >= 80
        leaks_without_context = [
            table
            for table in tables
            if conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
        ]
        conn.rollback()
        set_tenant_context(conn, empty.tenant_id)  # type: ignore[arg-type]
        leaks_other_tenant = [
            table
            for table in tables
            if conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE tenant_id <> :t"),  # noqa: S608
                {"t": empty.tenant_id},
            ).scalar_one()
        ]
        conn.rollback()
        # Témoin non vacant : sous le contexte de A, les tables peuplées ci-dessus sont visibles.
        set_tenant_context(conn, a.tenant_id)  # type: ignore[arg-type]
        visible = {
            table
            for table in (
                "public.site",
                "public.user_account",
                "public.vehicle",
                "public.driver",
                "public.fuel_tank",
            )
            if conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
        }
        conn.rollback()
    assert leaks_without_context == []
    assert leaks_other_tenant == []
    assert visible == {
        "public.site",
        "public.user_account",
        "public.vehicle",
        "public.driver",
        "public.fuel_tank",
    }


def test_rls_app_role_cannot_update_or_delete_rows_of_another_tenant(
    client: TestClient, api: Api, app_engine: Engine
) -> None:
    """Écriture brute sous le contexte de B sur chaque table modifiable par mf_app : 0 ligne touchée en A."""
    a = _populate(client, api)
    b = api.tenant(sites=())
    touched: list[str] = []
    checked = 0
    with app_engine.connect() as conn:
        set_tenant_context(conn, b.tenant_id)  # type: ignore[arg-type]
        for schema, name, _rls, _forced, partition in _tenant_tables(conn):
            if partition:
                continue
            table = f"{schema}.{name}"
            column = conn.execute(
                text(
                    "SELECT a.attname FROM pg_attribute a WHERE a.attrelid = CAST(:t AS regclass)"
                    " AND a.attnum > 0 AND NOT a.attisdropped AND a.attname <> 'tenant_id'"
                    " AND a.attgenerated = '' AND has_column_privilege(current_user, :t, a.attname, 'UPDATE')"
                    " ORDER BY a.attnum LIMIT 1"
                ),
                {"t": table},
            ).scalar_one_or_none()
            for statement in (
                f'UPDATE {table} SET "{column}" = "{column}" WHERE tenant_id = :a'  # noqa: S608
                if column
                else None,
                f"DELETE FROM {table} WHERE tenant_id = :a"  # noqa: S608
                if conn.execute(
                    text("SELECT has_table_privilege(current_user, :t, 'DELETE')"), {"t": table}
                ).scalar_one()
                else None,
            ):
                if statement is None:
                    continue
                savepoint = conn.begin_nested()
                try:
                    result = conn.execute(text(statement), {"a": a.tenant_id})
                except DBAPIError:
                    savepoint.rollback()  # trigger d'immuabilité, etc. : aucune ligne modifiée non plus
                    continue
                checked += 1
                if result.rowcount:
                    touched.append(f"{statement} → {result.rowcount}")
                savepoint.rollback()
        conn.rollback()
    assert checked >= 50
    assert touched == []


# --- Références étrangères sur un objet légitime (IDOR « mixte ») ---------------------------------------


def _refused(resp) -> bool:  # type: ignore[no-untyped-def]
    return resp.status_code in (403, 404, 422) and resp.json()["code"] != "VALIDATION_ERROR"


def test_site_scoped_role_cannot_move_its_objects_to_a_site_it_does_not_hold(
    client: TestClient, api: Api
) -> None:
    """Un OPS_MANAGER (resp. HR) de S1 ne déplace pas un véhicule (resp. conducteur) vers S2 : l'objet
    sortirait de sa portée et entrerait dans un site où il n'a aucun droit."""
    t = api.tenant()
    ops_s1 = api.user(t, "OPS_MANAGER", "SITE", "S1")
    hr_s1 = api.user(t, "HR", "SITE", "S1")
    vehicle = _vehicle(client, t, "S1", "PARC-MV1")
    driver = client.post(
        f"{API}/drivers",
        headers=hr_s1.headers,
        json={
            "site_id": str(t.sites["S1"]),
            "employee_number": "MAT-MV1",
            "last_name": "Nom-Test",
            "first_name": "M",
        },
    ).json()["driver_id"]
    for url, actor in ((f"{API}/vehicles/{vehicle}", ops_s1), (f"{API}/drivers/{driver}", hr_s1)):
        resp = client.patch(
            url,
            headers={**actor.headers, "If-Match": _etag(client, url, actor.headers)},
            json={"site_id": str(t.sites["S2"])},
        )
        assert _refused(resp), (url, resp.text)
        assert client.get(url, headers=t.admin.headers if "vehicles" in url else hr_s1.headers).json()[
            "site_id"
        ] == str(t.sites["S1"])


def test_foreign_people_and_partners_cannot_be_referenced_in_a_body(client: TestClient, api: Api) -> None:
    """Sous-traitant, responsable d'action HSE, compte GPS d'un conducteur : identifiants d'un autre tenant
    (ou d'un compte sans portée sur le site) refusés, rien n'est rattaché."""
    a, b = api.tenant(), api.tenant()
    foreign_user = api.user(b, "OPS_MANAGER")
    foreign_partner = client.post(
        f"{API}/subcontractors",
        headers=b.admin.headers,
        json={"code": "ST-B", "legal_name": "Sous-traitant B"},
    )
    assert foreign_partner.status_code == 201, foreign_partner.text
    ops = api.user(a, "OPS_MANAGER")
    hse = api.user(a, "HSE")
    hr = api.user(a, "HR")
    ops_s2 = api.user(a, "OPS_MANAGER", "SITE", "S2")
    vehicle = _vehicle(client, a, "S1", "PARC-REF1")
    url = f"{API}/vehicles/{vehicle}"
    partner = client.patch(
        url,
        headers={**ops.headers, "If-Match": _etag(client, url, ops.headers)},
        json={
            "ownership_type": "SUBCONTRACTED",
            "subcontractor_id": foreign_partner.json()["subcontractor_id"],
        },
    )
    assert _refused(partner), partner.text
    assert client.get(url, headers=ops.headers).json().get("subcontractor_id") is None

    incident = client.post(
        f"{API}/hse/incidents",
        headers=ops.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "category": "NEAR_MISS",
            "severity": "LOW",
            "title": "Presque-accident fictif",
            "description": "Description fictive de l'événement observé.",
            "occurred_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        },
    ).json()["hse_incident_id"]
    for owner in (foreign_user.user_id, ops_s2.user_id):
        action = client.post(
            f"{API}/hse/incidents/{incident}/actions",
            headers=hse.headers,
            json={"title": "Action fictive", "owner_user_id": str(owner), "due_date": "2099-01-01"},
        )
        assert _refused(action), (owner, action.text)

    driver = client.post(
        f"{API}/drivers",
        headers=hr.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "employee_number": "MAT-REF1",
            "last_name": "Nom-Test",
            "first_name": "R",
        },
    ).json()["driver_id"]
    gps_url = f"{API}/drivers/{driver}/gps-account"
    linked = client.post(
        gps_url, headers=a.admin.headers, json={"user_account_id": str(foreign_user.user_id)}
    )
    assert _refused(linked), linked.text

    qualification = client.post(
        f"{API}/sites/{a.sites['S1']}/mining/tolerance-qualifications",
        headers=ops.headers,
        json={
            "tolerance_m": 2.0,
            "survey_source": "Campagne topographique fictive",
            "measurement_method": "GNSS RTK",
            "instrument_precision_m": 0.05,
            "surveyed_on": "2026-11-20",
            "referential_version": "topo-ref-v3",
            "justification": "Levé périmétrique fictif",
            "responsible_user_id": str(foreign_user.user_id),
        },
    )
    assert _refused(qualification), qualification.text
