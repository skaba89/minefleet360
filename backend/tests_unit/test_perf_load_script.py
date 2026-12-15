"""Garde-fous de `scripts/perf_load.py` (lot 19, mesures de charge HTTP locales).

Sans réseau ni base : les écrans mesurés existent dans la matrice d'autorisation et restent lisibles par le
compte AUDITOR utilisé par la sonde ; percentiles, relevé PostgreSQL et garde « API locale » sont vérifiés.
"""

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import perf_load  # noqa: E402

from app.authz.matrix import load_matrix  # noqa: E402


@pytest.mark.parametrize("mix", ["demo", "exploitation"])
def test_every_measured_call_is_a_get_route_readable_by_auditor(mix: str) -> None:
    matrix = load_matrix()
    by_route = matrix.route_permissions()
    for label, paths, weight in perf_load._mix(mix):
        assert weight > 0, label
        for path in paths:
            route = path.split("?")[0]
            permission = by_route.get(("GET", route))
            assert permission is not None, (label, route)
            assert "TENANT" in matrix.permissions[permission].grants.get("AUDITOR", ()), (label, permission)


def test_exploitation_mix_covers_the_main_operator_journeys() -> None:
    routes = {p.split("?")[0] for _, paths, _ in perf_load._mix("exploitation") for p in paths}
    assert {
        "/control-tower/signals",
        "/vehicles/gps/latest",
        "/missions",
        "/fuel/dashboard",
        "/data-quality/report",
        "/dispatch-indicators",
    } <= routes


def test_percentile_is_nearest_rank_on_sorted_values() -> None:
    values = [float(v) for v in range(1, 101)]
    assert perf_load.pct(values, 0.5) == 51.0
    assert perf_load.pct(values, 0.95) == 95.0
    assert perf_load.pct(values, 0.99) == 99.0
    assert perf_load.pct([7.0], 0.99) == 7.0


def test_pg_sampler_tracks_peaks_lock_waits_and_slow_queries() -> None:
    sampler = perf_load.PgSampler(slow_ms=200)
    sampler.observe(
        [
            ("active", None, 250.0, "SELECT a FROM t WHERE x = $1"),
            ("active", "Lock", 10.0, "UPDATE t SET y = $1"),
            ("idle in transaction", None, None, "SELECT 1"),
            ("idle", None, None, "SELECT 1"),
        ]
    )
    sampler.observe([("active", None, 900.0, "SELECT a FROM t WHERE x = $1"), ("idle", None, None, "")])
    assert (sampler.max_total, sampler.max_active, sampler.max_idle_in_tx) == (4, 2, 1)
    assert sampler.lock_waits == 1
    assert sampler.slow == {"SELECT a FROM t WHERE x = $1": 900.0}


def test_only_a_local_api_is_accepted() -> None:
    assert perf_load.LOCAL.match("http://127.0.0.1:8107")
    assert perf_load.LOCAL.match("http://localhost:8000")
    assert not perf_load.LOCAL.match("https://recette.example.org")
    assert not perf_load.LOCAL.match("http://10.0.0.5:8000")
