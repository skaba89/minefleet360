from types import SimpleNamespace
from typing import cast

import pytest

from app.core.config import Settings
from app.demo import guards


def test_production_refused_before_database(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected() -> list[str]:
        pytest.fail("Production must be refused before accessing the database")

    monkeypatch.setattr(guards, "non_demo_customer_tenants", unexpected)
    settings = cast(Settings, SimpleNamespace(env="production"))
    with pytest.raises(guards.DemoRefused, match="production"):
        guards.ensure_demo_database(settings)


def test_mixed_database_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guards, "non_demo_customer_tenants", lambda: ["real-customer"])
    settings = cast(Settings, SimpleNamespace(env="staging"))
    with pytest.raises(guards.DemoRefused, match="non DEMO"):
        guards.ensure_demo_database(settings)


def test_demo_only_staging_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guards, "non_demo_customer_tenants", lambda: [])
    settings = cast(Settings, SimpleNamespace(env="staging"))
    guards.ensure_demo_database(settings)
