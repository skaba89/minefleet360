"""Lot 19 (charge HTTP) : une écriture détachée n'attend jamais une seconde connexion du pool principal.

Un refus 403 est audité dans sa propre transaction (`record_detached`) alors que la requête détient déjà
une connexion (authentification, droits). Sur le pool principal (5 + 10 connexions par processus), autant
de refus simultanés que de connexions du pool s'attendent les uns les autres jusqu'au délai du pool (30 s),
puis échouent en 500 ; pendant ce temps, toutes les requêtes du processus attendent aussi. Mesuré en local
le 15 décembre 2026 (docs/PERFORMANCE_HTTP_LOCAL_2026-12.md).

Reproduction déterministe : un pool principal d'UNE connexion. Le refus doit rester un 403 audité.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import db
from app.core.config import get_settings
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_gps_future_quarantine import _quarantaine
from tests.test_gps_simulateur_degrades import _envoi, _tracker


@contextmanager
def one_connection_main_pool() -> Iterator[None]:
    """Pool principal réduit à une connexion, une seconde d'attente au plus avant TimeoutError."""
    tiny = create_engine(
        get_settings().database_url(), pool_size=1, max_overflow=0, pool_timeout=1, hide_parameters=True
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "_engine", tiny)
        patch.setattr(db, "_session_factory", sessionmaker(bind=tiny, expire_on_commit=False, autoflush=True))
        try:
            yield
        finally:
            patch.undo()
            tiny.dispose()


def test_denial_audit_does_not_need_a_second_main_pool_connection(api: Api, client: TestClient) -> None:
    tenant = api.tenant(sites=("S1",))
    hr = api.user(tenant, "HR")
    with one_connection_main_pool():
        resp = client.get(f"{API}/audit-events", headers=hr.headers)
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "PERMISSION_DENIED"
    events = client.get(
        f"{API}/audit-events", headers=tenant.admin.headers, params={"action": "audit.event.read"}
    ).json()["items"]
    denied = [e for e in events if e["outcome"] == "DENIED" and e["reason"] == "PERMISSION_DENIED"]
    assert any(e["actor_user_id"] == str(hr.user_id) for e in denied)


def test_future_gps_point_quarantine_does_not_need_a_second_main_pool_connection(
    client: TestClient,
    w: World,  # noqa: F811
) -> None:
    """La trace d'un point futur refusé (0094) est écrite hors transaction : même contrainte que l'audit."""
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    with one_connection_main_pool():
        status = _envoi(client, token, device, 1, datetime.now(UTC) + timedelta(minutes=5))
    assert status == 409
    assert len(_quarantaine(w.t.tenant_id, device)) == 1
