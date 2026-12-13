"""Rappels de la tour de contrôle : délais, destinataires, portée ; horloge figée, PostgreSQL réel."""

from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app.authz.dependencies import Authorized
from app.authz.matrix import load_matrix
from app.authz.principal import Grant, Principal, evaluate
from app.cli import change_iot_entitlement
from app.control_tower.reminders import RULES
from app.control_tower.schemas import SignalPage
from app.control_tower.service import SignalFilters, list_signals
from app.control_tower.sources import BY_SOURCE
from app.core.clock import FrozenClock
from app.core.db import new_session
from app.core.http import PageParams
from app.core.tenancy import set_tenant_context
from tests.conftest import API, Account, Api, TenantFixture
from tests.test_control_tower import NOW, _get, _ids, _ok, _signals

SECOND = timedelta(seconds=1)


def _read(
    t: TenantFixture, who: Account, role: str, at: datetime, site: str | None = None, mine: bool = True
) -> SignalPage:
    grant = Grant(role, "SITE" if site else "TENANT", t.sites[site] if site else None)
    principal = Principal(who.user_id, t.tenant_id, "CUSTOMER", who.user_id, (grant,))
    scope = evaluate(principal, "supervision.signal.read")
    assert scope is not None
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        auth = Authorized(principal, scope, db, FrozenClock(at))
        return list_signals(auth, PageParams(page=1, page_size=100), SignalFilters(reminders_only=mine))


def _found(page: SignalPage) -> dict[str, str | None]:
    return {item.source: item.reminder for item in page.items}


def test_rules_only_name_known_sources_and_permissions() -> None:
    for source, rule in RULES.items():
        assert source in BY_SOURCE and rule.handle in load_matrix().permissions
        assert timedelta(0) <= rule.remind_after < rule.escalate_after


def test_reminders_follow_the_delays_and_reach_the_right_people(client: TestClient, api: Api) -> None:
    t = api.tenant()
    assert change_iot_entitlement(t.tenant_id, True, "Rappels", True) == 0
    ops, hse, auditor = api.user(t, "OPS_MANAGER"), api.user(t, "HSE"), api.user(t, "AUDITOR")
    _signals(client, t, ops, "S1")
    everything = _read(t, ops, "OPS_MANAGER", NOW, mine=False)
    since = {i.source: i.due_at or i.occurred_at for i in everything.items}
    assert set(RULES) <= set(since)

    for source, rule in RULES.items():
        for moment, level in (
            (since[source] + rule.remind_after - SECOND, None),
            (since[source] + rule.remind_after, "REMINDER"),
            (since[source] + rule.escalate_after - SECOND, "REMINDER"),
            (since[source] + rule.escalate_after, "ESCALATED"),
        ):
            if source == "HSE_ACTION" and level is None:
                continue  # avant l'échéance, l'action n'est pas encore un signal
            assert _found(_read(t, ops, "OPS_MANAGER", moment, mine=False)).get(source) == level, source
            # Sans responsable : la personne habilitée est prévenue. L'action HSE a un porteur : ici `ops`.
            assert _found(_read(t, ops, "OPS_MANAGER", moment)).get(source) == level, source
            # Lire sans pouvoir traiter ne suffit pas à être relancé.
            assert source not in _found(_read(t, auditor, "AUDITOR", moment)), source

    # Le HSE n'est relancé pour l'action d'un autre qu'à l'escalade.
    rule, start = RULES["HSE_ACTION"], since["HSE_ACTION"]
    assert "HSE_ACTION" not in _found(_read(t, hse, "HSE", start + rule.escalate_after - SECOND))
    assert _found(_read(t, hse, "HSE", start + rule.escalate_after))["HSE_ACTION"] == "ESCALATED"
    # Un responsable d'un autre site n'est jamais relancé pour celui-ci.
    other = api.user(t, "OPS_MANAGER", "SITE", "S2")
    assert _read(t, other, "OPS_MANAGER", NOW + timedelta(days=30), site="S2").total == 0


def test_owner_is_reminded_first_and_handling_stops_the_reminder(client: TestClient, api: Api) -> None:
    t = api.tenant()
    assert change_iot_entitlement(t.tenant_id, True, "Rappels", True) == 0
    ops, fuel = api.user(t, "OPS_MANAGER"), api.user(t, "FUEL_MANAGER", "SITE", "S1")
    signals, _ = _signals(client, t, ops, "S1")
    case = f"{API}/fuel/anomaly-cases/{signals['FUEL_PUMP_ANOMALY']}"
    _ok(client.post(f"{case}/assignments", headers=ops.headers, json={"assignee_user_id": str(fuel.user_id)}))
    rule = RULES["FUEL_PUMP_ANOMALY"]
    early, late = NOW + rule.remind_after + timedelta(hours=1), NOW + rule.escalate_after + timedelta(hours=1)

    def pump(who: Account, role: str, at: datetime, site: str | None = None) -> str | None:
        return _found(_read(t, who, role, at, site)).get("FUEL_PUMP_ANOMALY")

    assert pump(fuel, "FUEL_MANAGER", early, "S1") == "REMINDER"
    assert pump(ops, "OPS_MANAGER", early) is None
    assert pump(ops, "OPS_MANAGER", late) == pump(fuel, "FUEL_MANAGER", late, "S1") == "ESCALATED"

    body = {"event_type": "ACKNOWLEDGED", "justification": "Prise en charge fictive"}
    _ok(client.post(f"{case}/events", headers=fuel.headers, json=body))
    assert pump(fuel, "FUEL_MANAGER", late, "S1") is None
    _ok(
        client.post(f"{API}/gps/alerts/{signals['GPS_ALERT']}/acknowledge", headers=ops.headers, json={}), 200
    )
    _ok(client.post(f"{API}/fuel/alerts/{signals['FUEL_STOCK_ALERT']}/acknowledge", headers=ops.headers), 200)
    left = _found(_read(t, ops, "OPS_MANAGER", late))
    assert set(left) == {"WHEEL_REVIEW", "HSE_ACTION"}


def test_reminder_filter_over_http(client: TestClient, api: Api) -> None:
    t, other = api.tenant(), api.tenant()
    ops, stranger = api.user(t, "OPS_MANAGER"), api.user(other, "OPS_MANAGER")
    assert change_iot_entitlement(t.tenant_id, True, "Rappels", True) == 0
    signals, _ = _signals(client, t, ops, "S1")
    page = _get(client, ops.headers, reminders_only=True)
    # Jeu d'essai : alerte GPS ouverte depuis 1 h, roue mesurée il y a 2 h, action HSE en retard de 4 jours.
    assert _ids(page) == {(s, signals[s]) for s in ("GPS_ALERT", "WHEEL_REVIEW", "HSE_ACTION")}
    assert page["total"] == 3
    assert {i["source"]: i["reminder"] for i in page["items"]} == {
        "GPS_ALERT": "REMINDER",
        "WHEEL_REVIEW": "REMINDER",
        "HSE_ACTION": "ESCALATED",
    }
    assert _get(client, stranger.headers, reminders_only=True)["total"] == 0
