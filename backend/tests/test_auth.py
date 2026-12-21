"""US-1.05, US-1.08, US-1.09, US-1.10, US-1.02 (effet sur les sessions) — authentification."""

import asyncio
import json
import logging
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.db import new_session
from app.core.email import MemoryEmailSender
from app.core.tenancy import set_tenant_context
from app.identity import auth_service
from tests.conftest import API, PASSWORD, Api, bearer, last_token


def _login(client: TestClient, code: str, email: str, password: str = PASSWORD):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/auth/login", json={"workspace_code": code, "email": email, "password": password}
    )


def _strip(body: dict) -> dict:  # type: ignore[type-arg]
    return {k: v for k, v in body.items() if k != "request_id"}


def test_login_success_sets_httponly_refresh_cookie(client: TestClient, api: Api) -> None:
    t = api.tenant()
    resp = _login(client, t.code, t.admin.email)
    assert resp.status_code == 200
    cookie = resp.headers["set-cookie"]
    assert "mf_refresh=" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "Path=/api/v1/auth" in cookie
    assert client.get(f"{API}/me", headers=bearer(resp.json()["access_token"])).status_code == 200


def test_us108_a2_identical_401_for_all_failure_causes(client: TestClient, api: Api) -> None:
    t = api.tenant()
    invited = api.user(t, "HR", activate=False)
    disabled = api.user(t, "HR")
    version = client.get(f"{API}/users/{disabled.user_id}", headers=t.admin.headers).headers["ETag"]
    assert (
        client.post(
            f"{API}/users/{disabled.user_id}/deactivate", headers={**t.admin.headers, "If-Match": version}
        ).status_code
        == 200
    )
    suspended = api.tenant()

    cases = [
        _login(client, "code-inconnu-x", t.admin.email),
        _login(client, t.code, "inconnu@example.com"),
        _login(client, t.code, t.admin.email, "mauvais-mot-de-passe"),
        _login(client, t.code, invited.email),
        _login(client, t.code, disabled.email),
    ]
    platform = api.platform()
    etag = client.get(f"{API}/platform/tenants/{suspended.tenant_id}", headers=platform).headers["ETag"]
    assert (
        client.post(
            f"{API}/platform/tenants/{suspended.tenant_id}/suspend",
            headers={**platform, "If-Match": etag},
            json={"reason": "Test de suspension"},
        ).status_code
        == 200
    )
    cases.append(_login(client, suspended.code, suspended.admin.email))
    # Le code du tenant plateforme n'est pas accepté sur l'entrée tenant.
    cases.append(_login(client, get_settings().platform_tenant_code, "plateforme@example.com"))

    assert [r.status_code for r in cases] == [401] * len(cases)
    bodies = {str(_strip(r.json())) for r in cases}
    assert len(bodies) == 1 and "INVALID_CREDENTIALS" in bodies.pop()


def test_us102_suspension_revokes_existing_sessions(client: TestClient, api: Api) -> None:
    t = api.tenant()
    assert client.get(f"{API}/tenant", headers=t.admin.headers).status_code == 200
    platform = api.platform()
    etag = client.get(f"{API}/platform/tenants/{t.tenant_id}", headers=platform).headers["ETag"]
    resp = client.post(
        f"{API}/platform/tenants/{t.tenant_id}/suspend",
        headers={**platform, "If-Match": etag},
        json={"reason": "Impayé fictif"},
    )
    assert resp.status_code == 200 and resp.json()["status"] == "SUSPENDED"
    after = client.get(f"{API}/tenant", headers=t.admin.headers)
    assert after.status_code == 401 and after.json()["code"] == "AUTH_REQUIRED"

    etag = client.get(f"{API}/platform/tenants/{t.tenant_id}", headers=platform).headers["ETag"]
    assert (
        client.post(
            f"{API}/platform/tenants/{t.tenant_id}/reactivate",
            headers={**platform, "If-Match": etag},
            json={"reason": "Régularisé"},
        ).status_code
        == 200
    )
    assert _login(client, t.code, t.admin.email).status_code == 200


def test_us108_a3_rate_limited_after_max_failures(client: TestClient, api: Api) -> None:
    t = api.tenant()
    settings = get_settings()
    for _ in range(settings.login_max_failures):
        assert _login(client, t.code, t.admin.email, "faux-mot-de-passe").status_code == 401
    blocked = _login(client, t.code, t.admin.email)
    assert blocked.status_code == 429 and blocked.json()["code"] == "RATE_LIMITED"
    assert "retry-after" in blocked.headers


def test_us108_a4_same_email_in_two_tenants_opens_the_right_tenant(client: TestClient, api: Api) -> None:
    a, b = api.tenant(), api.tenant()
    shared = f"partage.{uuid.uuid4().hex[:6]}@example.com"
    for tenant in (a, b):
        resp = client.post(
            f"{API}/users",
            headers=tenant.admin.headers,
            json={
                "email": shared,
                "display_name": "Nom-Test Partagé",
                "role_code": "HR",
                "scope_type": "TENANT",
            },
        )
        assert resp.status_code == 201, resp.text
        api.activate(shared)
    me = client.get(f"{API}/me", headers=api.login(a.code, shared)).json()
    assert me["workspace_code"] == a.code


def test_refresh_rotates_and_reuse_revokes_session(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    first = _login(client, t.code, t.admin.email)
    old_cookie = first.cookies["mf_refresh"]
    client.cookies.clear()
    rotated = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": old_cookie})
    assert rotated.status_code == 200
    new_cookie = rotated.cookies["mf_refresh"]
    assert new_cookie != old_cookie
    client.cookies.clear()

    # Rejeu de l'ancien refresh hors fenêtre de grâce (fenêtre ramenée à zéro, restaurée par monkeypatch).
    monkeypatch.setattr(get_settings(), "refresh_grace_period", timedelta(0))
    replay = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": old_cookie})
    client.cookies.clear()
    assert replay.status_code == 401
    # La session entière est révoquée : le refresh légitime et le jeton d'accès ne marchent plus.
    assert client.post(f"{API}/auth/refresh", cookies={"mf_refresh": new_cookie}).status_code == 401
    client.cookies.clear()
    assert client.get(f"{API}/me", headers=bearer(rotated.json()["access_token"])).status_code == 401


def test_refresh_rejects_foreign_origin(client: TestClient, api: Api) -> None:
    t = api.tenant()
    cookie = _login(client, t.code, t.admin.email).cookies["mf_refresh"]
    client.cookies.clear()
    resp = client.post(
        f"{API}/auth/refresh", cookies={"mf_refresh": cookie}, headers={"Origin": "https://evil.example"}
    )
    client.cookies.clear()
    assert resp.status_code == 401


def test_us109_logout_revokes_session_and_is_idempotent(client: TestClient, api: Api) -> None:
    t = api.tenant()
    resp = _login(client, t.code, t.admin.email)
    access, cookie = resp.json()["access_token"], resp.cookies["mf_refresh"]
    client.cookies.clear()
    assert client.post(f"{API}/auth/logout", cookies={"mf_refresh": cookie}).status_code == 204
    client.cookies.clear()
    assert client.get(f"{API}/me", headers=bearer(access)).status_code == 401
    assert client.post(f"{API}/auth/logout", cookies={"mf_refresh": cookie}).status_code == 204
    client.cookies.clear()
    assert client.post(f"{API}/auth/logout").status_code == 204


def test_us105_invitation_token_single_use_and_invalid_cases(
    client: TestClient, api: Api, outbox: MemoryEmailSender
) -> None:
    t = api.tenant()
    invited = api.user(t, "HR", activate=False)
    token = last_token(outbox, invited.email)
    weak = client.post(f"{API}/auth/invitations/accept", json={"token": token, "password": "court"})
    assert weak.status_code == 422 and weak.json()["code"] == "PASSWORD_POLICY_VIOLATION"
    ok = client.post(f"{API}/auth/invitations/accept", json={"token": token, "password": PASSWORD})
    assert ok.status_code == 204
    reused = client.post(f"{API}/auth/invitations/accept", json={"token": token, "password": PASSWORD})
    tampered = client.post(
        f"{API}/auth/invitations/accept", json={"token": token[:-4] + "AAAA", "password": PASSWORD}
    )
    foreign_tenant = token.replace(str(t.tenant_id), str(uuid.uuid4()))
    other = client.post(
        f"{API}/auth/invitations/accept", json={"token": foreign_tenant, "password": PASSWORD}
    )
    for resp in (reused, tampered, other):
        assert resp.status_code == 422 and resp.json()["code"] == "TOKEN_INVALID"


def test_us110_password_reset_flow_revokes_sessions(
    client: TestClient, api: Api, outbox: MemoryEmailSender
) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    unknown = client.post(
        f"{API}/auth/password/reset-request", json={"workspace_code": t.code, "email": "absent@example.com"}
    )
    known = client.post(
        f"{API}/auth/password/reset-request", json={"workspace_code": t.code, "email": hr.email}
    )
    assert unknown.status_code == known.status_code == 202
    assert _strip(unknown.json()) == _strip(known.json())

    token = last_token(outbox, hr.email)
    new_password = "Nouveau-mot-de-passe-fictif-9"
    assert (
        client.post(
            f"{API}/auth/password/reset-confirm", json={"token": token, "password": new_password}
        ).status_code
        == 204
    )
    assert client.get(f"{API}/me", headers=hr.headers).status_code == 401
    assert _login(client, t.code, hr.email, new_password).status_code == 200
    again = client.post(f"{API}/auth/password/reset-confirm", json={"token": token, "password": new_password})
    assert again.json()["code"] == "TOKEN_INVALID"


def test_password_change_voids_a_pending_reset_link(
    client: TestClient, api: Api, outbox: MemoryEmailSender
) -> None:
    tenant = api.tenant()
    account = api.user(tenant, "HSE")
    asked = client.post(
        f"{API}/auth/password/reset-request", json={"workspace_code": tenant.code, "email": account.email}
    )
    assert asked.status_code == 202
    token = last_token(outbox, account.email)
    changed = client.post(
        f"{API}/me/password",
        headers=account.headers,
        json={"current_password": PASSWORD, "new_password": "Nouvelle-Phrase-2026!"},
    )
    assert changed.status_code == 204, changed.text
    replay = client.post(
        f"{API}/auth/password/reset-confirm", json={"token": token, "password": "Reprise-Illicite-2026!"}
    )
    assert replay.json()["code"] == "TOKEN_INVALID"


def test_change_own_password_keeps_current_session_only(client: TestClient, api: Api) -> None:
    t = api.tenant()
    other_session = api.login(t.code, t.admin.email)
    resp = client.post(
        f"{API}/me/password",
        headers=t.admin.headers,
        json={"current_password": PASSWORD, "new_password": "Autre-mot-de-passe-fictif-7"},
    )
    assert resp.status_code == 204
    assert client.get(f"{API}/me", headers=t.admin.headers).status_code == 200
    assert client.get(f"{API}/me", headers=other_session).status_code == 401


def test_expired_or_forged_access_token_is_401(client: TestClient) -> None:
    for header in ({}, bearer("abc.def.ghi"), {"Authorization": "Basic xyz"}):
        resp = client.get(f"{API}/me", headers=header)
        assert resp.status_code == 401 and resp.json()["code"] == "AUTH_REQUIRED"


def test_change_password_guessing_is_rate_limited_and_revokes_session(client: TestClient, api: Api) -> None:
    t = api.tenant()
    settings = get_settings()
    statuses = [
        client.post(
            f"{API}/me/password",
            headers=t.admin.headers,
            json={"current_password": f"essai-{i}", "new_password": "Autre-mot-de-passe-fictif-7"},
        ).status_code
        for i in range(settings.login_max_failures)
    ]
    assert statuses[:-1] == [422] * (settings.login_max_failures - 1) and statuses[-1] == 429
    assert client.get(f"{API}/me", headers=t.admin.headers).status_code == 401


def _suspend(client: TestClient, api: Api, tenant_id: uuid.UUID):  # type: ignore[no-untyped-def]
    platform = api.platform()
    etag = client.get(f"{API}/platform/tenants/{tenant_id}", headers=platform).headers.get("ETag", '"1"')
    return client.post(
        f"{API}/platform/tenants/{tenant_id}/suspend",
        headers={**platform, "If-Match": etag},
        json={"reason": "Test de suspension"},
    )


def test_us102_a5_platform_tenant_cannot_be_suspended(client: TestClient, api: Api) -> None:
    from app.core.tenancy import PLATFORM_TENANT_ID

    resp = _suspend(client, api, PLATFORM_TENANT_ID)
    assert (resp.status_code, resp.json()["code"]) == (422, "VALIDATION_ERROR")


def test_us105_a4_invitation_of_suspended_tenant_is_invalid(
    client: TestClient, api: Api, outbox: MemoryEmailSender
) -> None:
    t = api.tenant()
    invited = api.user(t, "HR", activate=False)
    token = last_token(outbox, invited.email)
    assert _suspend(client, api, t.tenant_id).status_code == 200
    resp = client.post(f"{API}/auth/invitations/accept", json={"token": token, "password": PASSWORD})
    assert (resp.status_code, resp.json()["code"]) == (422, "TOKEN_INVALID")


def test_us110_a4_reset_requests_are_rate_limited(client: TestClient, api: Api) -> None:
    t = api.tenant()
    body = {"workspace_code": t.code, "email": t.admin.email}
    statuses = [
        client.post(f"{API}/auth/password/reset-request", json=body).status_code
        for _ in range(get_settings().login_max_failures + 1)
    ]
    assert statuses[-1] == 429 and set(statuses[:-1]) == {202}


def _post_raw(app: object, path: str, body: dict, events: list[str]) -> int:  # type: ignore[type-arg]
    """Appel ASGI direct : note quand la réponse part, avant les tâches différées (TestClient les attend)."""
    raw = json.dumps(body).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
        "client": ("203.0.113.7", 1234),
        "server": ("testserver", 80),
    }
    status_code = 0

    async def receive() -> dict:  # type: ignore[type-arg]
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message: dict) -> None:  # type: ignore[type-arg]
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
        if message["type"] == "http.response.body" and not message.get("more_body"):
            events.append("réponse envoyée")

    asyncio.run(app(scope, receive, send))  # type: ignore[operator]
    return status_code


def test_p1313_reset_request_answers_before_any_account_lookup(
    client: TestClient, api: Api, outbox: MemoryEmailSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Oracle temporel (P13-13) : la 202 part avant la recherche du compte, existant ou non ; le lien suit."""
    t = api.tenant()
    hr = api.user(t, "HR")
    events: list[str] = []
    deferred = auth_service.request_password_reset

    def spy(*args: object, **kwargs: object) -> object:
        events.append("recherche du compte")
        return deferred(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(auth_service, "request_password_reset", spy)
    for address in (hr.email, "absent@example.com"):
        events.clear()
        body = {"workspace_code": t.code, "email": address}
        assert _post_raw(client.app, f"{API}/auth/password/reset-request", body, events) == 202
        assert events == ["réponse envoyée", "recherche du compte"], address
    assert last_token(outbox, hr.email)
    # L'audit de la demande est écrit par la tâche différée, avec l'IP de la requête d'origine.
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        ip = db.execute(
            select(AuditEvent.ip_address).where(
                AuditEvent.tenant_id == t.tenant_id, AuditEvent.action == "user.password_reset_request"
            )
        ).scalar_one()
    assert str(ip) == "203.0.113.7"


def test_p1313_reset_request_database_failure_after_response_stays_silent(
    client: TestClient,
    api: Api,
    outbox: MemoryEmailSender,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")

    def broken(*args: object, **kwargs: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("base indisponible (simulée)"))

    monkeypatch.setattr(auth_service, "request_password_reset", broken)
    before = len(outbox.outbox)
    with caplog.at_level(logging.ERROR, logger="minefleet.security"):
        resp = client.post(
            f"{API}/auth/password/reset-request", json={"workspace_code": t.code, "email": hr.email}
        )
    assert resp.status_code == 202
    assert len(outbox.outbox) == before
    assert "password_reset_request_failed" in caplog.text
