"""Quarantaine de l'horodatage GPS futur (0094) : trace du refus hors rétention.

Chaque scénario passe par la vraie API traceur puis vérifie la quarantaine :
le refus contractuel (409) est inchangé, la position refusée n'entre jamais
dans `fleet_gps_position` (ni alertes, ni métriques), la trace reste
inspectable par l'exploitation qui peut la rejeter motivé. Les seuils sont
resserrés par variables d'environnement, comme les tests de drapeaux.

Complète `test_horodatage_futur_refuse_sans_ecriture` (test_gps_quality_flags) :
ce dernier reste vrai (aucune position écrite) ; la quarantaine est la trace
en plus, jamais un remplacement du contrat.
"""

import os
import uuid as uuid_module
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_gps_simulateur_degrades import _compte_positions, _envoi, _tracker

os.environ.setdefault("MF_GPS_LATE_THRESHOLD_SECONDS", "10")
os.environ.setdefault("MF_GPS_CLOCK_SKEW_TOLERANCE_SECONDS", "2")

API_CST = "/api/v1"


def _quarantaine(tenant_id, device: str) -> list:
    db: Session = new_session()
    try:
        set_tenant_context(db, tenant_id)
        return db.execute(
            text(
                "SELECT status, discard_reason FROM fleet_gps_quarantined_position"
                " WHERE device_id = :d ORDER BY received_at DESC"
            ),
            {"d": device},
        ).all()
    finally:
        db.close()


def test_horodatage_futur_quarantaine_hors_retention(client, w: World) -> None:  # noqa: F811
    """§1.3 : un point de plus de 2 minutes dans le futur reste refusé (409),
    n'entre pas dans la rétention, et laisse une trace PENDING inspectable ;
    la séquence anti-rejeu n'a pas avancé (le point suivant est accepté)."""
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    depart = datetime.now(UTC)
    assert _envoi(client, token, device, 1, depart + timedelta(minutes=5)) == 409
    assert _compte_positions(w.t.tenant_id) == 0
    lignes = _quarantaine(w.t.tenant_id, device)
    assert len(lignes) == 1
    assert lignes[0].status == "PENDING"
    assert lignes[0].discard_reason is None
    # La séquence suivante reste acceptée : le compteur anti-rejeu n'a pas avancé.
    assert _envoi(client, token, device, 2, depart + timedelta(seconds=2)) == 204
    assert _compte_positions(w.t.tenant_id) == 1


def test_rejeu_point_futur_pas_de_doublon(client, w: World) -> None:  # noqa: F811
    """Le rejeu du même point futur ne duplique pas la trace (contrainte
    unique tenant/device/recorded_at) ; le refus reste 409."""
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    futur = datetime.now(UTC) + timedelta(minutes=5)
    assert _envoi(client, token, device, 1, futur) == 409
    assert _envoi(client, token, device, 1, futur) == 409
    assert _compte_positions(w.t.tenant_id) == 0
    assert len(_quarantaine(w.t.tenant_id, device)) == 1


def test_point_futur_dans_fenetre_contrat_non_quarantaine(client, w: World) -> None:  # noqa: F811
    """Non régressif : un point dans la fenêtre du contrat (≤ 2 min) reste une
    position écrite (jamais quarantainée) — la frontière est celle du contrat."""
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    depart = datetime.now(UTC)
    assert _envoi(client, token, device, 1, depart + timedelta(seconds=1)) == 204
    assert _compte_positions(w.t.tenant_id) == 1
    assert _quarantaine(w.t.tenant_id, device) == []


def test_liste_et_rejet_motive_via_api(client, w: World) -> None:  # noqa: F811
    """La quarantaine est exposée à l'exploitation (fleet.gps.manage) : liste
    PENDING, rejet motivé (DISCARDED + audit), puis re-décision impossible."""
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    depart = datetime.now(UTC)
    assert _envoi(client, token, device, 1, depart + timedelta(minutes=5)) == 409
    liste = client.get(f"{API_CST}/vehicles/{vehicle}/gps/quarantine", headers=w.ops.headers)
    assert liste.status_code == 200, liste.text
    items = liste.json()
    assert len(items) == 1
    assert items[0]["status"] == "PENDING"
    assert items[0]["device_id"] == device
    quarantine_id = items[0]["quarantine_id"]
    rejet = client.post(
        f"{API_CST}/vehicles/{vehicle}/gps/quarantine/{quarantine_id}/discard",
        headers=w.ops.headers,
        json={"reason": "Horloge du traceur déréglée, point impossible"},
    )
    assert rejet.status_code == 200, rejet.text
    assert rejet.json()["status"] == "DISCARDED"
    assert rejet.json()["discard_reason"] == "Horloge du traceur déréglée, point impossible"
    # La trace reste visible (tous statuts) ; la rétention des positions est intacte.
    liste = client.get(f"{API_CST}/vehicles/{vehicle}/gps/quarantine", headers=w.ops.headers)
    assert liste.status_code == 200
    assert [item["status"] for item in liste.json()] == ["DISCARDED"]
    assert _compte_positions(w.t.tenant_id) == 0
    # Une seconde décision est un conflit : l'UPDATE conditionnel est la garde.
    second = client.post(
        f"{API_CST}/vehicles/{vehicle}/gps/quarantine/{quarantine_id}/discard",
        headers=w.ops.headers,
        json={"reason": "Second rejet interdit"},
    )
    assert second.status_code == 409, second.text
    # L'audit de la décision est tracé.
    db: Session = new_session()
    try:
        set_tenant_context(db, w.t.tenant_id)
        audit = db.execute(
            text(
                "SELECT count(*) FROM audit_event WHERE action = 'gps.quarantine.discard' AND entity_id = :e"
            ),
            {"e": uuid_module.UUID(quarantine_id)},
        ).scalar_one()
        assert audit == 1
    finally:
        db.close()


def test_quarantaine_refusee_sans_permission(client, w: World) -> None:  # noqa: F811
    """RBAC : la quarantaine est du fleet.gps.manage ; un DISPATCHER (hors
    grants de la permission) est refusé avant toute lecture."""
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    depart = datetime.now(UTC)
    assert _envoi(client, token, device, 1, depart + timedelta(minutes=5)) == 409
    assert len(_quarantaine(w.t.tenant_id, device)) == 1
    liste = client.get(f"{API_CST}/vehicles/{vehicle}/gps/quarantine", headers=w.dispatcher.headers)
    assert liste.status_code == 403, liste.text
    rejet = client.post(
        f"{API_CST}/vehicles/{vehicle}/gps/quarantine/{uuid_module.uuid4()}/discard",
        headers=w.dispatcher.headers,
        json={"reason": "Sans permission"},
    )
    assert rejet.status_code == 403, rejet.text


def test_vehicule_etranger_indistinguable(client, w: World) -> None:  # noqa: F811
    """Un véhicule d'un autre tenant est un 404 indistinguable d'un manquant."""
    liste = client.get(f"{API_CST}/vehicles/{uuid_module.uuid4()}/gps/quarantine", headers=w.ops.headers)
    assert liste.status_code == 404, liste.text


def test_echec_de_quarantaine_journalise_sans_position(client, w: World, monkeypatch, caplog, capsys) -> None:  # noqa: F811
    """Une trace impossible à écrire ne change pas le refus (409), mais l'exploitation en est informée ;
    ni coordonnées ni valeurs SQL dans le journal, et rien sur la sortie standard."""
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)

    def panne(*_args, **_kwargs) -> None:
        raise RuntimeError("valeur 9.51 sensible")

    monkeypatch.setattr("app.fleet.gps_atomic_ingestion.quarantine_future_position", panne)
    with caplog.at_level("ERROR", logger="minefleet.gps"):
        assert _envoi(client, token, device, 1, datetime.now(UTC) + timedelta(minutes=5)) == 409
    (trace,) = [r for r in caplog.records if r.name == "minefleet.gps"]
    assert trace.getMessage() == "gps_quarantine_write_failed"
    assert (trace.vehicle_id, trace.error_type) == (str(vehicle), "RuntimeError")
    assert "sensible" not in caplog.text
    assert "DBG" not in capsys.readouterr().out
    assert _quarantaine(w.t.tenant_id, device) == []
