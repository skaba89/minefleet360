"""`demo verify` sans ancrage : chaque société est vérifiée au jour de son chargement, pas au jour courant."""

import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from app.demo import verify


def _capture(monkeypatch: pytest.MonkeyPatch, created: datetime) -> dict[str, list[date | None]]:
    seen: dict[str, list[date | None]] = {}
    tenant = SimpleNamespace(tenant_id=uuid.uuid4(), is_demo=True, created_at=created)
    monkeypatch.setattr(verify, "_demo_tenant_ids", dict)
    monkeypatch.setattr(verify, "_tenant", lambda code: tenant)
    for name in (
        "_isolation",
        "_rotations_weighed",
        "_fuel_balances",
        "_breakdowns_immobilize",
        "_tyres_consistent",
    ):
        monkeypatch.setattr(verify, name, lambda *args: [])
    for name in (
        "_tonnage_matches_indicators",
        "_costs_recomputed",
        "_revenue_recomputed",
        "_gps_matches_rotations",
    ):

        def record(code: str, tenant_id: uuid.UUID, day: date | None, name: str = name) -> list[verify.Check]:
            seen.setdefault(name, []).append(day)
            return []

        monkeypatch.setattr(verify, name, record)
    return seen


def test_without_anchor_each_tenant_is_checked_on_its_loading_day(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _capture(monkeypatch, datetime(2026, 12, 31, 6, 52, tzinfo=UTC))
    verify.verify_demo()
    assert len(seen) == 4
    assert all(days and set(days) == {date(2026, 12, 31)} for days in seen.values()), seen


def test_an_explicit_anchor_still_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _capture(monkeypatch, datetime(2026, 12, 31, 6, 52, tzinfo=UTC))
    verify.verify_demo(date(2026, 12, 20))
    assert all(set(days) == {date(2026, 12, 20)} for days in seen.values()), seen
