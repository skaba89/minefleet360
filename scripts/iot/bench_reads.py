"""FINAL99 P02-C : latence et plans des lectures Smart Wheel sous mf_app et RLS (base *_test jetable).

Charger d'abord bench_sql.sql, puis depuis backend/ : python ../scripts/iot/bench_reads.py [--plans]
Mesure en processus, sans HTTP ni concurrence : comparatif avant/après, pas une capacité.
"""

import inspect
import statistics
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import event

from app.authz.dependencies import Authorized
from app.authz.principal import Grant, Principal, evaluate
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.iot import review_decision
from app.iot.measurement_read import read_wheel_history
from app.iot.review_access import authorized_sensor_reviews

TENANT = UUID("00000000-0000-4000-8000-00000000b000")
SITE = UUID("00000000-0000-4000-8000-00000000b001")
SENSOR = UUID("00000000-0000-4000-8001-000000000120")
END = datetime(2026, 12, 2, tzinfo=UTC)
RUNS = 30


def main() -> None:
    if not get_settings().db_name.endswith("_test"):
        raise SystemExit("Base *_test exigée.")
    principal = Principal(SITE, TENANT, "CUSTOMER", SITE, (Grant("TENANT_ADMIN", "TENANT", None),))
    with new_session() as db:
        set_tenant_context(db, TENANT)
        scope = evaluate(principal, "iot.registry.read")
        assert scope is not None
        auth = Authorized(principal, scope, db, SystemClock())
        month: dict[str, Any] = {"sensor_id": SENSOR, "start": END - timedelta(days=31), "end": END}
        week = {**month, "start": END - timedelta(days=7)}
        cases: dict[str, Callable[[], object]] = {
            "historique 31 j, limite 500": lambda: read_wheel_history(
                db, tenant_id=TENANT, site_ids=(SITE,), limit=500, **month
            ),
            "observations 7 j, limite 100": lambda: authorized_sensor_reviews(auth, limit=100, **week),
            "observations 31 j, limite 500": lambda: authorized_sensor_reviews(auth, limit=500, **month),
        }
        decisions = review_decision.list_sensor_review_decisions
        extra = {"offset": 0} if "offset" in inspect.signature(decisions).parameters else {}
        cases["décisions 31 j, limite 500"] = lambda: decisions(auth, limit=500, **extra, **month)
        try:
            from app.iot.review_state import list_sensor_review_states
        except ImportError:
            pass
        else:
            cases["états 31 j, limite 500"] = lambda: list_sensor_review_states(auth, limit=500, **month)
        captured: list[tuple[str, Any]] = []
        event.listen(
            db.get_bind(),
            "before_cursor_execute",
            lambda c, cur, sql, par, ctx, many: captured.append((sql, par)),
        )
        for name, call in cases.items():
            call()
            samples = []
            for _ in range(RUNS):
                db.expire_all()
                started = time.perf_counter()
                call()
                samples.append((time.perf_counter() - started) * 1000)
            samples.sort()
            p50, p95 = statistics.median(samples), samples[int(RUNS * 0.95)]
            print(f"{name:32} p50 {p50:7.1f} ms   p95 {p95:7.1f} ms")
            if "--plans" in sys.argv:
                sql, parameters = max(captured, key=lambda item: len(item[0]))
                plan = db.connection().exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + sql, parameters)
                print("\n".join(f"    {row[0]}" for row in plan))
            captured.clear()


if __name__ == "__main__":
    main()
