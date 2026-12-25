"""FINAL99 P14-04 : latence et plans des faits analytiques sous mf_app et RLS (base *_test jetable).

Charger d'abord bench.sql, puis depuis backend/ : python ../scripts/marts/bench_reads.py [--plans]
Appelle `read_mart_page` et `last_source_at` (les SELECT réels de l'API), en processus et sans HTTP : mesure
SYNTHÉTIQUE sur données fictives, à un seul client ; ni capacité, ni engagement de service.
"""

import statistics
import sys
import time
from collections.abc import Callable
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import event, text

from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.marts.read import last_source_at, read_mart_page

TENANT = UUID("00000000-0000-4000-8000-00000000a404")
MONTH = (date(2026, 11, 24), date(2026, 12, 23))  # 30 jours
YEAR = (date(2025, 12, 23), date(2026, 12, 23))  # 366 jours, borne de l'API
RUNS = 40


def main() -> None:
    if not get_settings().db_name.endswith("_test"):
        raise SystemExit("Base *_test exigée.")
    with new_session() as db:
        set_tenant_context(db, TENANT)
        role = db.execute(text("SELECT current_user, row_security_active('rotation')")).one()
        print("rôle", role[0], "RLS active", role[1])
        site = db.execute(text("SELECT min(site_id::text) FROM site")).scalar_one()
        vehicle = db.execute(text("SELECT min(vehicle_id::text) FROM vehicle")).scalar_one()

        def page(
            mart: str, period: tuple[date, date], limit: int = 200, offset: int = 0, **filters: Any
        ) -> Callable[[], int]:
            def call() -> int:
                kwargs = {"site_ids": None, **filters}
                return read_mart_page(
                    db, mart, start=period[0], end=period[1], limit=limit, offset=offset, **kwargs
                ).total

            return call

        def last(mart: str) -> Callable[[], int]:
            return lambda: int(last_source_at(db, mart, site_ids=None) is not None)

        one_site, one_vehicle = {"site_ids": [UUID(site)]}, {"vehicle_id": UUID(vehicle)}
        cases: dict[str, Callable[[], int]] = {}
        for mart in ("production", "fuel", "maintenance", "availability", "rotations"):
            cases[f"{mart}, 30 j"] = page(mart, MONTH)
            cases[f"{mart}, 366 j"] = page(mart, YEAR)
            cases[f"{mart}, 30 j, un site"] = page(mart, MONTH, **one_site)
            if mart != "production":
                cases[f"{mart}, 366 j, un engin"] = page(mart, YEAR, **one_vehicle)
            cases[f"{mart}, dernière source"] = last(mart)
        cases["rotations, 366 j, page 100"] = page("rotations", YEAR, offset=19_800)
        cases["rotations, 366 j, export"] = page("rotations", YEAR, limit=50_000)

        captured: list[tuple[str, Any]] = []
        event.listen(
            db.get_bind(),
            "before_cursor_execute",
            lambda conn, cursor, sql, parameters, context, many: captured.append((sql, parameters)),
        )
        for name, call in cases.items():
            total = call()  # premier appel hors mesure
            captured.clear()
            samples = []
            for _ in range(RUNS):
                started = time.perf_counter()
                call()
                samples.append((time.perf_counter() - started) * 1000)
            samples.sort()
            p50, p95 = statistics.median(samples), samples[int(RUNS * 0.95) - 1]
            print(
                f"{name:32} n {RUNS} p50 {p50:7.1f} ms  p95 {p95:7.1f} ms  max {samples[-1]:7.1f} ms"
                f"  total {total}",
                flush=True,
            )
            if "--plans" in sys.argv:
                sql, parameters = captured[-1]
                plan = db.connection().exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + sql, parameters)
                print("\n".join(f"    {row[0]}" for row in plan), flush=True)


if __name__ == "__main__":
    main()
