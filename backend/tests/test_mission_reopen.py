"""D4-B (décisions F1, F2, F3 du 31-12-2026) : réouverture d'une mission terminée par le régulateur.

- `REOPENED` admis seulement depuis `COMPLETED`, motif obligatoire, jamais en saisie différée, dans les 72 h
  (heure du serveur) qui suivent la dernière fin ; reprise au retour à vide, puis nouvelle fin possible ;
- engin ou conducteur repris entre-temps par une autre mission en cours : refus explicite ;
- F1/F2 : `last_completion` ne retient qu'une mission terminée, à sa DERNIÈRE fin.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.dispatch.completion import last_completion
from tests.conftest import API
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _event, _mission, _refs

ONE_ROTATION = ("DEPARTED", "ARRIVED_LOADING", "LOADED", "ARRIVED_UNLOADING", "COMPLETED")


def _completed_mission(client: TestClient, w: World, assignment: dict[str, Any] | None = None) -> str:  # noqa: F811
    mid = str(
        _mission(client, w, assignment or _assignment(client, w), _refs(client, w)).json()["mission_id"]
    )
    for event in ONE_ROTATION:
        resp = _event(client, w, mid, event, headers=w.dispatcher.headers)
        assert resp.status_code == 200, (event, resp.text)
    return mid


def _finished(w: World, mission_id: str) -> list[datetime]:  # noqa: F811
    """Fin(s) retenue(s) par la règle F1/F2 pour cette mission (0 ou 1 ligne)."""
    done = last_completion()
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        rows = list(
            db.execute(
                select(done.c.completed_at).where(done.c.mission_id == uuid.UUID(mission_id))
            ).scalars()
        )
        db.rollback()
        return rows


def test_reopen_then_enter_a_new_rotation_and_complete_again(client: TestClient, w: World) -> None:  # noqa: F811
    mid = _completed_mission(client, w)
    first_end = _finished(w, mid)
    assert len(first_end) == 1

    no_reason = _event(client, w, mid, "REOPENED", headers=w.dispatcher.headers)
    assert (no_reason.status_code, no_reason.json()["code"]) == (422, "STATUS_REASON_REQUIRED")
    reopened = _event(client, w, mid, "REOPENED", headers=w.dispatcher.headers, reason_code="ENTRY_ERROR")
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "EN_ROUTE_EMPTY"
    # F1 : rouverte, elle ne compte plus comme terminée.
    assert _finished(w, mid) == []
    again = _event(client, w, mid, "REOPENED", headers=w.dispatcher.headers, reason_code="ENTRY_ERROR")
    assert (again.status_code, again.json()["code"]) == (409, "MISSION_STATE_INVALID")

    for event in ("ARRIVED_LOADING", "LOADED", "ARRIVED_UNLOADING", "COMPLETED"):
        resp = _event(client, w, mid, event, headers=w.dispatcher.headers)
        assert resp.status_code == 200, (event, resp.text)
    final = client.get(f"{API}/missions/{mid}", headers=w.ops.headers).json()
    assert final["status"] == "COMPLETED" and final["rotations_completed"] == 2
    types = [e["event_type"] for e in final["events"]]
    assert types.count("COMPLETED") == 2 and types.count("REOPENED") == 1
    # F2 : la fin retenue est la DERNIÈRE.
    second_end = _finished(w, mid)
    assert len(second_end) == 1 and second_end[0] > first_end[0]

    audit = client.get(f"{API}/audit-events", headers=w.t.admin.headers, params={"entity_id": mid}).json()
    reopen = [e for e in audit["items"] if e["action"] == "mission.reopened"]
    assert len(reopen) == 1
    assert reopen[0]["reason"] == "ENTRY_ERROR"
    assert reopen[0]["before_data"] == {"status": "COMPLETED"}
    assert reopen[0]["after_data"] == {"status": "EN_ROUTE_EMPTY"}


def test_reopen_is_refused_offline_outside_completed_and_after_the_window(
    client: TestClient,
    w: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mid = _completed_mission(client, w)
    deferred = _event(
        client,
        w,
        mid,
        "REOPENED",
        headers=w.dispatcher.headers,
        reason_code="ENTRY_ERROR",
        deferred=True,
        client_event_id=str(uuid.uuid4()),
        occurred_at="2026-12-31T00:00:00+00:00",
    )
    assert deferred.status_code == 422, deferred.text  # jamais depuis la file du téléphone

    running = str(_mission(client, w, _assignment(client, w), _refs(client, w)).json()["mission_id"])
    not_done = _event(client, w, running, "REOPENED", headers=w.dispatcher.headers, reason_code="ENTRY_ERROR")
    assert (not_done.status_code, not_done.json()["code"]) == (409, "MISSION_STATE_INVALID")

    monkeypatch.setattr(get_settings(), "mission_reopen_window", timedelta(0))
    late = _event(client, w, mid, "REOPENED", headers=w.dispatcher.headers, reason_code="ENTRY_ERROR")
    assert (late.status_code, late.json()["code"]) == (409, "MISSION_STATE_INVALID")
    assert late.json()["details"]["reason"] == "reopen_window_elapsed"
    assert len(_finished(w, mid)) == 1  # refus : rien n'a changé


def test_reopen_is_refused_when_the_vehicle_runs_another_mission(client: TestClient, w: World) -> None:  # noqa: F811
    assignment = _assignment(client, w)
    done = _completed_mission(client, w, assignment)
    other = str(_mission(client, w, assignment, _refs(client, w)).json()["mission_id"])
    assert _event(client, w, other, "DEPARTED", headers=w.dispatcher.headers).status_code == 200
    busy = _event(client, w, done, "REOPENED", headers=w.dispatcher.headers, reason_code="ENTRY_ERROR")
    assert (busy.status_code, busy.json()["code"]) == (409, "VEHICLE_ON_MISSION")
    assert client.get(f"{API}/missions/{done}", headers=w.ops.headers).json()["status"] == "COMPLETED"
