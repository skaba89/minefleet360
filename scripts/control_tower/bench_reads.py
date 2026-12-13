"""FINAL99 P03 : latence et plans de la Tour de contrôle sous mf_app et RLS (base *_test jetable).

Charger d'abord bench.sql, puis depuis backend/ : python ../scripts/control_tower/bench_reads.py [--plans]
Mesure en processus, sans HTTP ni concurrence : comparatif avant/après, pas une capacité.
"""

import statistics
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import event

from app.authz.dependencies import Authorized
from app.authz.principal import Grant, Principal, evaluate
from app.control_tower import service
from app.control_tower.service import SignalFilters, list_signals
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.db import new_session
from app.core.http import PageParams
from app.core.tenancy import set_tenant_context

TENANT = UUID("00000000-0000-4000-8000-00000000c000")
SITE = UUID("00000000-0000-4000-8001-000000000003")
RUNS = 15


def main() -> None:
    if not get_settings().db_name.endswith("_test"):
        raise SystemExit("Base *_test exigée.")
    principal = Principal(TENANT, TENANT, "CUSTOMER", TENANT, (Grant("OPS_MANAGER", "TENANT", None),))
    with new_session() as db:
        set_tenant_context(db, TENANT)
        scope = evaluate(principal, "supervision.signal.read")
        assert scope is not None
        auth = Authorized(principal, scope, db, SystemClock())
        today = SignalFilters(occurred_from=datetime(2026, 12, 13, tzinfo=UTC))
        cases: dict[str, Callable[[], Any]] = {
            "liste, page 1": lambda: list_signals(auth, PageParams(page=1, page_size=25), SignalFilters()),
            "liste, page 100": lambda: list_signals(
                auth, PageParams(page=100, page_size=25), SignalFilters()
            ),
            "liste, signaux du jour": lambda: list_signals(auth, PageParams(page=1, page_size=25), today),
            "liste, un site": lambda: list_signals(
                auth, PageParams(page=1, page_size=25), SignalFilters(site_id=SITE)
            ),
        }
        # Synthèse par site : absente avant le lot P03-B.
        if list_sites := getattr(service, "list_sites", None):
            cases["synthèse, 10 sites"] = lambda: list_sites(auth, PageParams(page=1, page_size=25))
        captured: list[tuple[str, Any]] = []
        event.listen(
            db.get_bind(),
            "before_cursor_execute",
            lambda conn, cursor, sql, parameters, context, many: captured.append((sql, parameters)),
        )
        for name, call in cases.items():
            total = call().total
            captured.clear()
            samples = []
            for _ in range(RUNS):
                started = time.perf_counter()
                call()
                samples.append((time.perf_counter() - started) * 1000)
            samples.sort()
            p50, p95 = statistics.median(samples), samples[int(RUNS * 0.95)]
            print(f"{name:26} p50 {p50:7.0f} ms   p95 {p95:7.0f} ms   total {total}")
            if "--plans" in sys.argv:
                sql, parameters = max(captured, key=lambda item: len(item[0]))
                plan = db.connection().exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + sql, parameters)
                print("\n".join(f"    {row[0]}" for row in plan))


if __name__ == "__main__":
    main()
