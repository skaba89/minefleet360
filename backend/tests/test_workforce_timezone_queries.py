"""Lot 19 (charge HTTP) : le fuseau d'un site est lu une fois par site, pas une fois par document (N+1).

`zones.setdefault(site, site_timezone(...))` évaluait la requête à chaque habilitation ou permis : 38
requêtes identiques pour 38 conducteurs de la société DEMO (relevé du 15 décembre 2026,
docs/PERFORMANCE_HTTP_LOCAL_2026-12.md).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event

from app.core.db import get_engine
from tests.conftest import API
from tests.test_assignment import World, _driver, w  # noqa: F401

DRIVERS = 6


@contextmanager
def timezone_queries() -> Iterator[list[str]]:
    seen: list[str] = []

    def listener(conn, cursor, statement, params, context, executemany) -> None:  # type: ignore[no-untyped-def]
        if "site.timezone" in statement and "tenant.default_timezone" in statement:
            seen.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", listener)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", listener)


def test_driver_list_reads_site_timezone_once(client: TestClient, w: World) -> None:  # noqa: F811
    for _ in range(DRIVERS):
        _driver(client, w)
    with timezone_queries() as seen:
        resp = client.get(f"{API}/drivers", headers=w.ops.headers, params={"site_id": str(w.t.sites["S1"])})
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == DRIVERS
    assert all(item["authorized_category_ids"] for item in resp.json()["items"])
    assert len(seen) == 1


def test_expirations_read_site_timezone_once(client: TestClient, w: World) -> None:  # noqa: F811
    soon = (datetime.now(UTC) + timedelta(days=5)).date().isoformat()
    for _ in range(DRIVERS):
        _driver(client, w, license_expiry=soon)
    with timezone_queries() as seen:
        resp = client.get(f"{API}/workforce/expirations", headers=w.hr.headers, params={"within_days": 30})
    assert resp.status_code == 200, resp.text
    assert len(resp.json()) >= DRIVERS
    assert len(seen) == 1
