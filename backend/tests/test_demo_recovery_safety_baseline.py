"""Baseline safety tests before extending historical DEMO recovery."""

from unittest.mock import patch

import pytest

from app.demo.guards import DemoRefused, ensure_demo_database


def test_production_refused_before_database_access():
    from types import SimpleNamespace

    with patch("app.demo.guards.non_demo_customer_tenants") as lookup:
        with pytest.raises(DemoRefused, match="production"):
            ensure_demo_database(SimpleNamespace(env="production"))
        lookup.assert_not_called()


def test_staging_with_real_customer_refused():
    from types import SimpleNamespace

    with patch("app.demo.guards.non_demo_customer_tenants", return_value=["real-client"]):
        with pytest.raises(DemoRefused, match="non DEMO"):
            ensure_demo_database(SimpleNamespace(env="staging"))


def test_staging_demo_only_allowed():
    from types import SimpleNamespace

    with patch("app.demo.guards.non_demo_customer_tenants", return_value=[]):
        ensure_demo_database(SimpleNamespace(env="staging"))
