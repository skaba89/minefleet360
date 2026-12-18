"""Rapports périodiques (FINAL99 P9-21, docs/REPORTS.md).

Réconciliation : chaque chiffre d'un rapport vaut exactement la carte du cockpit et le chiffre de la route
source (oracle indépendant de tests/test_cockpits.py) ; chaque tableau recopie la route source champ à champ.
Droits : un rapport par public, un élément seulement si sa source est lisible sur le site choisi, 404 hors
portée ou d'une autre société, 403 sans rôle de public. L'export CSV ne contient ni nom ni identifiant.
"""

import re
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.authz.matrix import load_matrix
from app.cockpits.service import BY_CODE as CARDS
from app.reports.service import EXTRA_SOURCES, EXTRAS, REPORTS, TABLES, figure_permissions
from tests.conftest import API, Account, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)
from tests.test_cockpits import _dec, _expected, seeded  # noqa: F401  (fixture seeded)
from tests.test_gps_metrics import _seed_stale_position

Json = dict[str, Any]
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
ALL = ["DIRECTION", "PRODUCTION", "MAINTENANCE", "FUEL", "HSE", "GPS", "DATA_QUALITY", "PROFITABILITY"]


def _report(client: TestClient, account: Account, **params: Any) -> Json:
    query = {k: v for k, v in params.items() if v is not None}
    resp = client.get(f"{API}/reports", headers=account.headers, params=query)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _src(client: TestClient, account: Account, path: str, **params: Any) -> Json:
    resp = client.get(f"{API}{path}", headers=account.headers, params={k: v for k, v in params.items() if v})
    assert resp.status_code == 200, (path, resp.text)
    return resp.json()  # type: ignore[no-any-return]


def _cell(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "oui" if value else "non"
    return str(value)


def _same_number(cell: str | None, value: Any) -> bool:
    if cell is None or value is None:
        return cell is None and value is None
    return Decimal(cell) == Decimal(str(value))


# --- Catalogue ----------------------------------------------------------------------------------------


def test_permissions_are_exactly_the_union_of_audiences() -> None:
    matrix = load_matrix().permissions
    union = set().union(*(r.audience for r in REPORTS))
    for name in ("supervision.report.read", "supervision.report.export"):
        assert set(matrix[name].grants) == union, name
    assert matrix["supervision.report.export"].audit_action == "report.export"


def test_catalogue_is_consistent() -> None:
    matrix = load_matrix().permissions
    assert [r.code for r in REPORTS] == ALL
    for report in REPORTS:
        assert report.sections, report.code
        for section in report.sections:
            assert section.figures or section.tables, (report.code, section.code)
            for code in section.figures:
                assert code in CARDS or code in EXTRAS, code
                assert set(figure_permissions(code)) <= set(matrix), code
            assert set(section.tables) <= set(TABLES), section.code
    assert {s.permission for s in EXTRA_SOURCES.values()} <= set(matrix)


# --- Réconciliation -----------------------------------------------------------------------------------


def _gps_expected(
    client: TestClient, who: Account, site_reader: Account, site: str | None, code: str
) -> Decimal | None:
    """`/gps/metrics` n'a pas de paramètre de site : sur un site, un compte limité à ce site le relit."""
    metrics = _src(client, site_reader, "/gps/metrics", minutes=1440)
    alerts = _src(client, who, "/gps/alerts", unacknowledged="true", page_size=1, site_id=site)
    values = {
        "GPS_POSITIONS_24H": metrics["positions_count"],
        "GPS_LATENCY_P95": metrics["ingestion_latency"]["p95_s"],
        "GPS_VEHICLES_REPORTING": metrics["freshness"]["vehicles_reporting"],
        "GPS_STALE_VEHICLES": metrics["freshness"]["stale_count"],
        "GPS_OPEN_ALERTS": alerts["total"],
    }
    assert set(values) == set(EXTRAS)
    return _dec(values[code])


def _check_table(client: TestClient, who: Account, out: Json, table: Json) -> None:
    """Chaque tableau recopie sa route source champ à champ (même période, même site)."""
    site = out["site_id"]
    period = {"from": out["period_start"], "to": out["period_end"], "site_id": site}
    rows = table["rows"]
    code = table["code"]
    if code in ("QUALITY_CHECKS", "GPS_QUALITY_CHECKS"):
        checks = _src(client, who, "/data-quality/report", period_days=out["period_days"], site_id=site)[
            "checks"
        ]
        if code == "GPS_QUALITY_CHECKS":
            checks = [c for c in checks if c["domain"] == "GPS"]
        assert [[r[0], r[2], r[4], r[5], r[6]] for r in rows] == [
            [c["code"], c["domain"], str(c["examined"]), str(c["to_review"]), c["status"]] for c in checks
        ]
    elif code == "PRODUCTION_BY_MATERIAL":
        q = {"period_start": out["period_start"], "period_end": out["period_end"], "site_id": site}
        source = _src(client, who, "/dispatch-indicators", **q)["rows"]
        assert [[r[1], r[3], r[6], r[7]] for r in rows] == [
            [
                s["material_name"],
                str(s["rotations_completed"]),
                str(s["measured_net_kg"]),
                str(s["pending_rotations"]),
            ]
            for s in source
        ]
    elif code == "RELIABILITY_BY_VEHICLE":
        source = _src(client, who, "/maintenance/reliability", **period)["vehicles"]
        assert len(rows) == len(source)
        for row, vehicle in zip(rows, source, strict=True):
            assert row[0] == vehicle["fleet_number"] and row[2] == vehicle["vehicle_status"]
            assert _same_number(row[3], vehicle["availability_percent"])
            assert row[4] == str(vehicle["failures"])
            assert _same_number(row[6], vehicle["mttr_hours"]) and _same_number(row[7], vehicle["mtbf_hours"])
    elif code in ("FUEL_FORECAST", "FUEL_SITE_DEVIATIONS"):
        analysis = _src(client, who, "/fuel/dashboard", analysis="true", **period)["analysis"]
        if code == "FUEL_FORECAST":
            tanks = analysis["tanks"]
            assert len(rows) == len(tanks) and tanks, "au moins une cuve dans le jeu"
            for row, tank in zip(rows, tanks, strict=True):
                assert row[1] == tank["tank_code"] and row[3] == tank["status"]
                assert row[4] == str(tank["history_days"]) and row[6] == str(len(tank["folds"]))
                assert _same_number(row[7], tank["error_share"])
                assert _same_number(row[10], tank["daily_mean_liters"])
                assert _same_number(row[12], tank["available_liters"])
                assert _same_number(row[18], tank["days_of_cover"])
        else:
            sites = analysis["sites"]
            assert [[r[0], r[3]] for r in rows] == [[s["site_code"], s["weekly"]["status"]] for s in sites]
            for row, s in zip(rows, sites, strict=True):
                assert _same_number(row[1], s["distributed_liters"])
    elif code == "GPS_ALERTS_BY_KIND":
        for row, kind in zip(
            rows, ["OVERSPEED", "RESTRICTED_ZONE_ENTRY", "SITE_BOUNDARY_EXIT", "SIGNAL_LOST"], strict=True
        ):
            total = _src(client, who, "/gps/alerts", unacknowledged="true", kind=kind, page_size=1)["total"]
            assert row[1] == str(total)
    else:
        raise AssertionError(f"tableau sans oracle : {code}")


@pytest.mark.parametrize("on_site", [False, True])
def test_every_item_reconciles_with_its_source_and_the_cockpit(
    client: TestClient,
    api: Api,
    seeded: World,  # noqa: F811
    on_site: bool,
) -> None:
    vehicle_s1 = _vehicle(client, seeded, "S1")
    vehicle_s2 = _vehicle(client, seeded, "S2")
    _seed_stale_position(seeded, vehicle_s1, "S1", 90)
    _seed_stale_position(seeded, vehicle_s2, "S2", 10)
    # AUDITOR : seul rôle qui lit toutes les sources (GPS compris) ; DIRECTION n'a pas l'historique GPS.
    auditor = api.user(seeded.t, "AUDITOR")
    site = str(seeded.t.sites["S1"]) if on_site else None
    site_reader = api.user(seeded.t, "OPS_MANAGER", "SITE", "S1") if on_site else auditor
    first = _report(client, auditor, site_id=site)
    assert [r["code"] for r in first["available"]] == ALL
    figures_seen: set[str] = set()
    tables_seen: set[str] = set()
    for summary in first["available"]:
        out = _report(client, auditor, report=summary["code"], site_id=site, period_days=30)
        assert out["hidden_items"] == 0 and out["hidden_sections"] == [], summary["code"]
        assert out["computed_by"].startswith("Chiffres calculés par l'application")
        assert out["generated_at"] and out["limits"] and out["sites"]
        if on_site:
            assert [s["site_id"] for s in out["sites"]] == [site]
        cockpit_cards: dict[str, Json] = {}
        for code in ("DIRECTION", "FINANCE", "OPERATIONS", "MAINTENANCE", "DISPATCH", "HSE", "FUEL"):
            cockpit = client.get(
                f"{API}/cockpits",
                headers=auditor.headers,
                params={k: v for k, v in {"cockpit": code, "site_id": site}.items() if v},
            ).json()
            # Même arrêté (5 minutes rondes) : sinon seule la source sert d'oracle.
            if cockpit["period_end"] == out["period_end"]:
                cockpit_cards.update({c["code"]: c for c in cockpit["cards"]})
        for section in out["sections"]:
            assert section["sources"], section["code"]
            for figure in section["figures"]:
                got = _dec(figure["value"])
                if figure["code"] in CARDS:
                    expected = _expected(client, auditor, out, figure["code"])
                    card = cockpit_cards.get(figure["code"])
                    if card is not None:
                        assert (figure["status"], got) == (card["status"], _dec(card["value"])), figure
                else:
                    expected = _gps_expected(client, auditor, site_reader, site, figure["code"])
                assert got == expected, (summary["code"], figure)
                if figure["status"] == "NO_DATA":
                    assert got is None
                assert figure["source"] and figure["definition"] and figure["period"]
                figures_seen.add(figure["code"])
            for table in section["tables"]:
                assert table["source"] and table["definition"] and not table["truncated"]
                assert all(len(r) == len(table["columns"]) for r in table["rows"])
                _check_table(client, auditor, out, table)
                tables_seen.add(table["code"])
    assert tables_seen == set(TABLES)
    used = {code for r in REPORTS for s in r.sections for code in s.figures}
    assert figures_seen == used
    # Jeu non vide : les chiffres peuplés le sont vraiment, et le site restreint bien la source GPS.
    gps = {
        f["code"]: _dec(f["value"])
        for s in _report(client, auditor, report="GPS", site_id=site)["sections"]
        for f in s["figures"]
    }
    assert gps["GPS_POSITIONS_24H"] == (1 if on_site else 2)
    assert gps["GPS_STALE_VEHICLES"] == 1


def test_contract_margin_never_shows_a_figure_and_only_fuel_has_a_forecast(
    client: TestClient,
    api: Api,
    seeded: World,  # noqa: F811
) -> None:
    finance = api.user(seeded.t, "FINANCE")
    out = _report(client, finance)
    assert out["report"] == "PROFITABILITY" and [r["code"] for r in out["available"]] == ["PROFITABILITY"]
    figures = {f["code"]: f for s in out["sections"] for f in s["figures"]}
    margin = figures["CONTRACT_MARGIN"]
    assert margin["status"] == "METHOD_NOT_VALIDATED" and margin["value"] is None
    assert any("non validée" in limit for s in out["sections"] for limit in s["limits"])
    forecasts = {t.code for t in TABLES.values() if "révision" in t.title}
    assert forecasts == {"FUEL_FORECAST"}


# --- Droits par rôle et par site ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "scope", "site", "offered", "hidden"),
    [
        (
            "DIRECTION",
            "TENANT",
            None,
            ["DIRECTION", "PRODUCTION", "MAINTENANCE", "FUEL", "HSE", "GPS", "DATA_QUALITY", "PROFITABILITY"],
            0,
        ),
        ("FINANCE", "SITE", "S1", ["PROFITABILITY"], 0),
        ("OPS_MANAGER", "SITE", "S1", ["PRODUCTION", "MAINTENANCE", "FUEL", "HSE", "GPS", "DATA_QUALITY"], 0),
        ("WORKSHOP_CHIEF", "TENANT", None, ["MAINTENANCE"], 0),
        # Le dispatcher ne lit ni la fiabilité : utilisation et productivité retirées.
        ("DISPATCHER", "SITE", "S1", ["PRODUCTION", "GPS"], 2),
        ("HSE", "SITE", "S1", ["HSE", "GPS"], 0),
        ("FUEL_MANAGER", "SITE", "S1", ["FUEL"], 0),
        ("AUDITOR", "TENANT", None, ALL, 0),
    ],
)
def test_each_role_sees_only_its_reports_and_readable_items(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
    role: str,
    scope: str,
    site: str | None,
    offered: list[str],
    hidden: int,
) -> None:
    account = api.user(w.t, role, scope, site)
    out = _report(client, account)
    assert [r["code"] for r in out["available"]] == offered and out["report"] == offered[0]
    assert out["hidden_items"] == hidden, (role, out["hidden_items"], out["hidden_sections"])
    if scope == "SITE":
        assert [s["site_id"] for s in out["sites"]] == [str(w.t.sites[site])]  # type: ignore[index]
    for code in set(ALL) - set(offered):
        resp = client.get(f"{API}/reports", headers=account.headers, params={"report": code})
        assert resp.status_code == 404 and resp.json()["code"] == "NOT_FOUND", (role, code)
        resp = client.get(f"{API}/reports/export", headers=account.headers, params={"report": code})
        assert resp.status_code == 404, (role, code)
    if scope == "SITE":
        for path in ("/reports", "/reports/export"):
            other = client.get(
                f"{API}{path}", headers=account.headers, params={"site_id": str(w.t.sites["S2"])}
            )
            assert other.status_code == 404 and other.json()["code"] == "NOT_FOUND"


def test_gps_report_sections_follow_module_rights(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    dispatcher = api.user(w.t, "DISPATCHER", "SITE", "S1")
    out = _report(client, dispatcher, report="GPS")
    # Ni historique GPS ni qualité des données : seules les alertes restent.
    assert [s["code"] for s in out["sections"]] == ["ALERTS"]
    assert out["hidden_sections"] == ["Suivi des positions", "Qualité des données GPS"]
    assert out["hidden_items"] == 5


@pytest.mark.parametrize("role", ["TENANT_ADMIN", "HR", "MECHANIC", "STOREKEEPER"])
def test_roles_without_audience_are_refused(client: TestClient, api: Api, w: World, role: str) -> None:  # noqa: F811
    account = api.user(w.t, role)
    for path in ("/reports", "/reports/export"):
        resp = client.get(f"{API}{path}", headers=account.headers)
        assert resp.status_code == 403 and resp.json()["code"] == "PERMISSION_DENIED", (role, path)


def test_item_needs_its_module_on_the_chosen_site(client: TestClient, api: Api, seeded: World) -> None:  # noqa: F811
    """Chef d'atelier sur S1 et HSE sur toute la société : sur S2, les éléments atelier disparaissent."""
    reader = api.user(seeded.t, "WORKSHOP_CHIEF", "SITE", "S1")
    body = {"user_account_id": str(reader.user_id), "role_code": "HSE", "scope_type": "TENANT"}
    assert (
        client.post(f"{API}/role-assignments", headers=seeded.t.admin.headers, json=body).status_code == 201
    )
    s1 = _report(client, reader, report="MAINTENANCE", site_id=str(seeded.t.sites["S1"]))
    s2 = _report(client, reader, report="MAINTENANCE", site_id=str(seeded.t.sites["S2"]))
    assert s1["hidden_items"] == 0
    assert [s["code"] for s in s2["sections"]] == ["WORKSHOP"]
    assert {f["code"] for f in s2["sections"][0]["figures"]} == {
        "OPEN_WORK_ORDERS",
        "FLEET_IN_MAINTENANCE",
        "FLEET_UNAVAILABLE",
    }
    assert s2["hidden_sections"] == ["Fiabilité", "Coût"]
    unavailable = next(f for f in s2["sections"][0]["figures"] if f["code"] == "FLEET_UNAVAILABLE")
    assert _dec(unavailable["value"]) == 0


def test_other_tenant_sees_nothing_of_ours(client: TestClient, api: Api, seeded: World) -> None:  # noqa: F811
    foreign = api.user(api.tenant(), "DIRECTION")
    for path in ("/reports", "/reports/export"):
        resp = client.get(
            f"{API}{path}", headers=foreign.headers, params={"site_id": str(seeded.t.sites["S1"])}
        )
        assert resp.status_code == 404 and resp.json()["code"] == "NOT_FOUND"
    ours = {str(v) for v in seeded.t.sites.values()}
    for code in ALL:
        out = _report(client, foreign, report=code)
        assert not ours & {s["site_id"] for s in out["sites"]}
        for section in out["sections"]:
            for figure in section["figures"]:
                if figure["code"] == "HSE_INCIDENTS" or figure["code"] == "FUEL_RECEIVED":
                    assert _dec(figure["value"]) in (None, 0), figure
            for table in section["tables"]:
                if table["code"] in ("FUEL_FORECAST", "RELIABILITY_BY_VEHICLE", "PRODUCTION_BY_MATERIAL"):
                    assert table["rows"] == [], table["code"]
        csv = client.get(f"{API}/reports/export", headers=foreign.headers, params={"report": code}).text
        assert not any(site in csv for site in ours)


def test_unknown_parameters_are_rejected(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    direction = api.user(w.t, "DIRECTION")
    for params in ({"period_days": 15}, {"report": "UNKNOWN"}, {"tenant_id": str(w.t.tenant_id)}):
        assert client.get(f"{API}/reports", headers=direction.headers, params=params).status_code == 422


# --- Export CSV ---------------------------------------------------------------------------------------


def test_csv_export_has_the_report_figures_and_no_person(client: TestClient, api: Api, seeded: World) -> None:  # noqa: F811
    auditor = api.user(seeded.t, "AUDITOR")
    people = [auditor, seeded.t.admin, *seeded.t.users.values()]
    for code in ALL:
        out = _report(client, auditor, report=code)
        resp = client.get(f"{API}/reports/export", headers=auditor.headers, params={"report": code})
        assert resp.status_code == 200, resp.text
        assert resp.headers["content-type"].startswith("text/csv")
        assert resp.headers["cache-control"] == "no-store"
        text = resp.content.decode("utf-8")
        assert text.startswith("﻿")
        lines = text.lstrip("﻿").split("\r\n")
        assert lines[0].startswith('"Rapport";"Section";"Élément"')
        assert int(resp.headers["X-Export-Rows"]) == len([line for line in lines[1:] if line])
        # Ni identifiant technique (UUID), ni nom, ni adresse électronique.
        assert UUID_RE.search(text) is None, code
        assert "Nom-Test" not in text and "@" not in text
        for person in people:
            assert str(person.user_id) not in text and person.email not in text
        assert "Chiffres calculés par l'application" in text and "PERIOD_START" in text
        # Chaque chiffre du rapport figure avec sa valeur.
        for section in out["sections"]:
            for figure in section["figures"]:
                value = "" if figure["value"] is None else figure["value"]
                assert f'"{figure["code"]}";"{figure["title"]}";"";"";"{value}"' in text, figure["code"]
    events = client.get(
        f"{API}/audit-events", headers=seeded.t.admin.headers, params={"action": "report.export"}
    ).json()["items"]
    assert len(events) == len(ALL) and {e["outcome"] for e in events} == {"SUCCESS"}
