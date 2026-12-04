"""Recovery eligibility checks never reset passwords or MFA."""

import argparse
from unittest.mock import Mock, patch

import pytest

from app.demo.cli import _recovery_plan
from app.demo.guards import DemoRefused


def args() -> argparse.Namespace:
    return argparse.Namespace(tenant="fictif-minier", email="test@example.invalid")


def test_guard_failure_precedes_database_access() -> None:
    with (
        patch("app.demo.guards.ensure_demo_database", side_effect=DemoRefused("blocked")),
        patch("app.core.db.new_session") as session,
        pytest.raises(DemoRefused),
    ):
        _recovery_plan(args())
    session.assert_not_called()


def test_non_demo_tenant_is_refused() -> None:
    db = Mock()
    db.scalar.return_value = Mock(is_demo=False)
    with (
        patch("app.demo.guards.ensure_demo_database"),
        patch("app.core.db.new_session", return_value=db),
        patch("app.core.tenancy.set_login_tenant_code"),
        pytest.raises(DemoRefused),
    ):
        _recovery_plan(args())
    db.commit.assert_not_called()
    db.rollback.assert_called_once()
    db.close.assert_called_once()


def test_active_demo_account_plan_is_read_only() -> None:
    db = Mock()
    tenant = Mock(is_demo=True, kind="CUSTOMER", status="ACTIVE")
    db.scalar.side_effect = [tenant, Mock()]
    with (
        patch("app.demo.guards.ensure_demo_database"),
        patch("app.core.db.new_session", return_value=db),
        patch("app.core.tenancy.set_login_tenant_code"),
        patch("app.core.tenancy.set_tenant_context"),
    ):
        assert _recovery_plan(args()) == 0
    db.commit.assert_not_called()
    db.add.assert_not_called()
    assert db.rollback.call_count == 2
    db.close.assert_called_once()
