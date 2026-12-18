"""P11-02 : deux rafraîchissements concurrents avec le même cookie (deux onglets, page fermée puis rouverte).

Contrat serveur sur lequel s'appuie le verrou Web Locks du client : la rotation est sérialisée par le verrou
de ligne, un seul appel l'obtient, l'autre reçoit 401 SANS révoquer la session (période de grâce, ADR-003),
et le cookie gagnant reste utilisable. Au-delà de la grâce, l'ancien cookie révoque toujours toute la
session (détection de rejeu non affaiblie).
"""

import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import new_session
from app.core.security import parse_composite_token
from app.core.tenancy import set_tenant_context
from app.identity.models import AuthSession
from tests.conftest import API, PASSWORD, Api


def _login_cookie(client: TestClient, code: str, email: str) -> str:
    response = client.post(
        f"{API}/auth/login", json={"workspace_code": code, "email": email, "password": PASSWORD}
    )
    assert response.status_code == 200
    cookie = str(response.cookies["mf_refresh"])
    client.cookies.clear()
    return cookie


def _revoked_reason(cookie: str) -> str | None:
    token = parse_composite_token(cookie)
    assert token is not None
    with new_session() as db:
        set_tenant_context(db, token.tenant_id)
        session = db.execute(
            select(AuthSession).where(AuthSession.auth_session_id == token.record_id)
        ).scalar_one()
        return session.revoked_reason


def test_concurrent_refreshes_with_same_cookie_rotate_once_without_revoking(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "refresh_grace_period", timedelta(minutes=5))
    tenant = api.tenant()
    cookie = _login_cookie(client, tenant.code, tenant.admin.email)
    barrier = threading.Barrier(2)
    results: list[tuple[int, str | None]] = []
    lock = threading.Lock()

    def tab(own: TestClient) -> None:
        # Un client (pot de cookies) par onglet : aucun cookie renouvelé ne fuit d'un fil à l'autre.
        own.cookies.set("mf_refresh", cookie)
        barrier.wait()
        response = own.post(f"{API}/auth/refresh")
        with lock:
            results.append((response.status_code, response.cookies.get("mf_refresh")))

    tabs = [TestClient(client.app, base_url="http://testserver") for _ in range(2)]
    threads = [threading.Thread(target=tab, args=(own,)) for own in tabs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    client.cookies.clear()

    statuses = sorted(status for status, _ in results)
    assert statuses == [200, 401]
    winner = next(new for status, new in results if status == 200)
    assert winner and winner != cookie
    # Le perdant de la course n'a pas révoqué la session : le cookie gagnant tourne encore.
    assert _revoked_reason(cookie) is None
    follow = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": winner})
    client.cookies.clear()
    assert follow.status_code == 200


def test_serialized_refreshes_present_the_rotated_cookie_and_never_fail(client: TestClient, api: Api) -> None:
    """Ce que garantit le verrou client : le second onglet présente le cookie renouvelé par le premier."""
    tenant = api.tenant()
    cookie = _login_cookie(client, tenant.code, tenant.admin.email)
    for _ in range(3):
        response = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": cookie})
        client.cookies.clear()
        assert response.status_code == 200
        cookie = response.cookies["mf_refresh"]
    assert _revoked_reason(cookie) is None


def test_stale_cookie_after_grace_still_revokes_the_session(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-régression ADR-003 : la correction P11-02 est côté client ; la détection de rejeu reste entière."""
    monkeypatch.setattr(get_settings(), "refresh_grace_period", timedelta(0))
    tenant = api.tenant()
    cookie = _login_cookie(client, tenant.code, tenant.admin.email)
    first = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": cookie})
    client.cookies.clear()
    assert first.status_code == 200
    replay = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": cookie})
    client.cookies.clear()
    assert replay.status_code == 401
    assert _revoked_reason(cookie) == "REFRESH_REUSE"
