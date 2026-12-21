"""P12-19 : trous de la matrice sécurité et reprise (docs/audit/final99-phase12/P12-19_SECURITE_DR.md).

Tests réels sur l'API et PostgreSQL jetable (aucun mock de la base ni du contrôle d'accès) :

1. Durée de vie des jetons : un jeton d'accès vaut exactement `access_token_ttl` (horloge de l'application
   avancée, pas d'attente) ; la session ne se renouvelle plus après `session_max_age`.
2. Jetons fabriqués : sans algorithme, signé d'une autre clé, d'un autre type (défi du second facteur), sans
   expiration, ou portant la société d'un autre client avec une signature valide : même 401, aucun accès.
3. Rotation de `MF_JWT_SECRET` telle que la décrit docs/ops/ROTATION_SECRETS.md : les jetons d'accès en cours
   tombent, la session se renouvelle par le cookie de rafraîchissement, sans nouvelle connexion.
4. Export hors périmètre : un export analytique sans filtre d'un compte limité à un site ne contient que ce
   site ; une autre société n'y lit rien ; chaque export n'est journalisé que dans la société qui l'a fait.
5. Configuration livrée : seul le proxy autonome publie un port hors de la boucle locale, la base jamais ;
   chaque image publiée porte un SBOM et une provenance.

Données entièrement fictives.
"""

import base64
import csv
import io
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.clock import FrozenClock
from app.core.config import get_settings
from app.core.security import MfaChallenge, credential_fingerprint, issue_mfa_challenge
from tests.conftest import API, PASSWORD, Api, TenantFixture, bearer
from tests.test_data_quality import _vehicle

REPO = Path(__file__).resolve().parents[2]
EXPORT_ACTIONS = ("analytics.mart.export", "report.export")


def _strip(resp: Any) -> dict[str, Any]:
    body = resp.json()
    assert isinstance(body, dict), resp.text
    return {k: v for k, v in body.items() if k != "request_id"}


def _login(client: TestClient, t: TenantFixture, email: str) -> Any:
    resp = client.post(
        f"{API}/auth/login", json={"workspace_code": t.code, "email": email, "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    return resp


def _claims(token: str) -> dict[str, Any]:
    # Lecture du contenu seulement (la signature est contrôlée par l'API, pas par ce test).
    return jwt.decode(token, options={"verify_signature": False})


def _at(timestamp: int | float) -> FrozenClock:
    return FrozenClock(datetime.fromtimestamp(timestamp, UTC))


def _b64(data: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


# --- 1. Durée de vie des jetons -----------------------------------------------------------------------------


def test_access_token_lives_exactly_the_configured_ttl(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    # Plafonds actuels (config.py, docs/ops/ROTATION_SECRETS.md) : les relever doit être une décision visible.
    assert settings.access_token_ttl <= timedelta(minutes=15)
    assert settings.session_max_age <= timedelta(hours=12)
    t = api.tenant()
    resp = _login(client, t, t.admin.email)
    token = resp.json()["access_token"]
    claims = _claims(token)
    ttl = int(settings.access_token_ttl.total_seconds())
    assert claims["exp"] - claims["iat"] == ttl == resp.json()["expires_in"]
    assert claims["typ"] == "access" and claims["tid"] == str(t.tenant_id)

    monkeypatch.setattr(client.app.state, "clock", _at(claims["exp"] - 1))  # type: ignore[attr-defined]
    assert client.get(f"{API}/me", headers=bearer(token)).status_code == 200
    monkeypatch.setattr(client.app.state, "clock", _at(claims["exp"]))  # type: ignore[attr-defined]
    expired = client.get(f"{API}/me", headers=bearer(token))
    anonymous = client.get(f"{API}/me")
    assert expired.status_code == anonymous.status_code == 401
    assert _strip(expired) == _strip(anonymous) and expired.json()["code"] == "AUTH_REQUIRED"


def test_session_cannot_be_renewed_after_its_maximum_age(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    max_age = int(get_settings().session_max_age.total_seconds())
    t = api.tenant()
    resp = _login(client, t, t.admin.email)
    issued_at = _claims(resp.json()["access_token"])["iat"]
    cookie = resp.cookies["mf_refresh"]
    client.cookies.clear()

    monkeypatch.setattr(client.app.state, "clock", _at(issued_at + max_age - 60))  # type: ignore[attr-defined]
    renewed = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": cookie})
    client.cookies.clear()
    assert renewed.status_code == 200, renewed.text
    cookie = renewed.cookies["mf_refresh"]
    # Un jeton émis juste avant la fin ne prolonge pas la session : il expire avec elle.
    late_token = renewed.json()["access_token"]

    monkeypatch.setattr(client.app.state, "clock", _at(issued_at + max_age + 2))  # type: ignore[attr-defined]
    refused = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": cookie})
    client.cookies.clear()
    assert refused.status_code == 401 and refused.json()["code"] == "AUTH_REQUIRED"
    assert client.get(f"{API}/me", headers=bearer(late_token)).status_code == 401


# --- 2. Jetons fabriqués ------------------------------------------------------------------------------------


def test_forged_tokens_get_the_same_401_including_a_validly_signed_foreign_tenant(
    client: TestClient, api: Api
) -> None:
    settings = get_settings()
    key = settings.jwt_secret.get_secret_value()
    a, b = api.tenant(), api.tenant()
    token_a = _login(client, a, a.admin.email).json()["access_token"]
    claims = _claims(token_a)
    assert client.get(f"{API}/me", headers=bearer(token_a)).status_code == 200
    now = datetime.now(UTC)

    no_exp = {k: v for k, v in claims.items() if k != "exp"}
    forged = {
        "sans algorithme": f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(claims)}.",
        "autre clé": jwt.encode(claims, "k" * 64, algorithm="HS256"),
        "sans expiration": jwt.encode(no_exp, key, algorithm="HS256"),
        "type non accès": jwt.encode({**claims, "typ": "mfa"}, key, algorithm="HS256"),
        "défi du second facteur": issue_mfa_challenge(
            MfaChallenge(uuid.UUID(claims["sub"]), a.tenant_id, credential_fingerprint(None)), now, settings
        ),
        # Signature valide, mais la société désignée est B : la session de A est invisible sous la RLS de B.
        "société B, session de A": jwt.encode({**claims, "tid": str(b.tenant_id)}, key, algorithm="HS256"),
        "société et compte de B, session de A": jwt.encode(
            {**claims, "tid": str(b.tenant_id), "sub": str(b.admin.user_id)}, key, algorithm="HS256"
        ),
    }
    reference = client.get(f"{API}/me")
    assert reference.status_code == 401
    for label, token in forged.items():
        for path in ("/me", "/vehicles", "/sites"):
            resp = client.get(f"{API}{path}", headers=bearer(token))
            assert resp.status_code == 401, (label, path, resp.text)
            assert _strip(resp) == _strip(reference), (label, path)


# --- 3. Rotation du secret de signature ---------------------------------------------------------------------


def test_jwt_secret_rotation_drops_access_tokens_but_sessions_renew_without_login(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    resp = _login(client, t, t.admin.email)
    old_token, cookie = resp.json()["access_token"], resp.cookies["mf_refresh"]
    client.cookies.clear()
    assert client.get(f"{API}/me", headers=bearer(old_token)).status_code == 200

    # Rotation (valeur de test tirée à l'exécution, rétablie par monkeypatch en fin de test).
    monkeypatch.setattr(get_settings(), "jwt_secret", SecretStr(secrets.token_hex(32)))
    dropped = client.get(f"{API}/me", headers=bearer(old_token))
    assert dropped.status_code == 401 and dropped.json()["code"] == "AUTH_REQUIRED"
    renewed = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": cookie})
    client.cookies.clear()
    assert renewed.status_code == 200, renewed.text
    me = client.get(f"{API}/me", headers=bearer(renewed.json()["access_token"]))
    assert me.status_code == 200 and me.json()["user_account_id"] == str(t.admin.user_id)


# --- 4. Export hors périmètre -------------------------------------------------------------------------------


def _csv_rows(resp: Any) -> list[dict[str, str]]:
    assert resp.status_code == 200, resp.text
    text = resp.content.decode("utf-8")
    assert text.startswith("﻿")
    return list(csv.DictReader(io.StringIO(text[1:], newline=""), delimiter=";"))


def _fleet(client: TestClient, t: TenantFixture, vehicle_id: str) -> str:
    resp = client.get(f"{API}/vehicles/{vehicle_id}", headers=t.admin.headers)
    assert resp.status_code == 200, resp.text
    return str(resp.json()["fleet_number"])


def _export_events(client: TestClient, t: TenantFixture) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for action in EXPORT_ACTIONS:
        resp = client.get(f"{API}/audit-events", headers=t.admin.headers, params={"action": action})
        assert resp.status_code == 200, resp.text
        events.extend(resp.json()["items"])
    return events


def test_unfiltered_export_of_a_site_scoped_account_holds_only_its_site(client: TestClient, api: Api) -> None:
    a, b = api.tenant(), api.tenant()
    v1, v2, vb = _vehicle(client, a, "S1"), _vehicle(client, a, "S2"), _vehicle(client, b, "S1")
    fleets = {"S1": _fleet(client, a, v1), "S2": _fleet(client, a, v2), "B": _fleet(client, b, vb)}
    today = datetime.now(UTC).date()
    period = {"from": (today - timedelta(days=2)).isoformat(), "to": today.isoformat()}
    url = f"{API}/analytics/availability/export"  # une ligne par engin et par jour, même sans événement

    whole = _csv_rows(client.get(url, headers=api.user(a, "OPS_MANAGER").headers, params=period))
    assert {r["fleet_number"] for r in whole} == {fleets["S1"], fleets["S2"]}
    assert len(whole) == 2 * 3

    s2_only = api.user(a, "OPS_MANAGER", "SITE", "S2")
    resp = client.get(url, headers=s2_only.headers, params=period)
    rows = _csv_rows(resp)
    assert {r["fleet_number"] for r in rows} == {fleets["S2"]} and {r["site_code"] for r in rows} == {"S2"}
    assert len(rows) == 3 and resp.headers["X-Export-Rows"] == "3"
    text = resp.content.decode("utf-8")
    for absent in (fleets["S1"], fleets["B"], v1, v2, str(a.sites["S1"]), str(a.sites["S2"])):
        assert absent not in text, absent
    # La lecture paginée donne le même périmètre que l'export.
    listed = client.get(f"{API}/analytics/availability", headers=s2_only.headers, params=period)
    assert listed.status_code == 200 and {i["vehicle_id"] for i in listed.json()["items"]} == {v2}

    foreign = _csv_rows(client.get(url, headers=api.user(b, "OPS_MANAGER").headers, params=period))
    assert {r["fleet_number"] for r in foreign} == {fleets["B"]}

    # Journal : chaque export dans la société qui l'a fait, avec le nombre de lignes réellement sorties.
    events_a, events_b = _export_events(client, a), _export_events(client, b)
    assert sorted(e["after_data"]["rows"] for e in events_a) == [3, 6]
    assert [e["after_data"]["rows"] for e in events_b] == [3]
    assert all(
        e["outcome"] == "SUCCESS" and e["after_data"]["fact"] == "availability" for e in events_a + events_b
    )


def test_site_scoped_account_cannot_widen_its_export_by_parameters(client: TestClient, api: Api) -> None:
    a, b = api.tenant(), api.tenant()
    v1 = _vehicle(client, a, "S1")
    today = datetime.now(UTC).date()
    period = {"from": (today - timedelta(days=1)).isoformat(), "to": today.isoformat()}
    s2_only = api.user(a, "OPS_MANAGER", "SITE", "S2")
    url = f"{API}/analytics/availability/export"
    # Paramètres qu'un client hostile pourrait ajouter : refusés avant toute lecture.
    for extra in (
        {"tenant_id": str(b.tenant_id)},
        {"site_ids": str(a.sites["S1"])},
        {"scope": "TENANT"},
        {"site_id": [str(a.sites["S2"]), str(a.sites["S1"])]},
    ):
        resp = client.get(url, headers=s2_only.headers, params={**period, **extra})
        assert resp.status_code in (404, 422), (extra, resp.text)
    resp = client.get(url, headers=s2_only.headers, params={**period, "vehicle_id": v1})
    assert resp.status_code == 404
    assert _export_events(client, a) == [] and _export_events(client, b) == []


# --- 5. Configuration livrée --------------------------------------------------------------------------------


def _published(port: str) -> bool:
    """Vrai si le port est publié hors de la boucle locale (`80:80`, `0.0.0.0:…`, `[::]:…`)."""
    return not str(port).startswith("127.0.0.1:")


def test_only_the_standalone_proxy_publishes_a_port_beyond_loopback_and_never_the_database() -> None:
    files = sorted((REPO / "infra/deploy").glob("docker-compose*.yml"))
    assert len(files) >= 4
    public: set[tuple[str, str]] = set()
    for path in files:
        services = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("services") or {}
        for name, service in services.items():
            ports = service.get("ports") or []
            if name == "db":
                assert not ports, path.name
            public |= {(path.name, name) for p in ports if _published(p)}
    assert public == {("docker-compose.prod.yml", "caddy")}
    caddy = yaml.safe_load((REPO / "infra/deploy/docker-compose.prod.yml").read_text(encoding="utf-8"))
    assert caddy["services"]["caddy"]["profiles"] == ["standalone-proxy"]


def test_every_published_image_carries_an_sbom_and_a_signed_provenance() -> None:
    workflow = yaml.safe_load((REPO / ".github/workflows/release-images.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["images"]
    assert {m["image"] for m in job["strategy"]["matrix"]["include"]} == {"api", "web"}
    build = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action@"))
    assert build["with"]["sbom"] is True
    assert build["with"]["provenance"] == "mode=max,version=v1"
    assert build["with"]["push"] is True
    runs = "\n".join(str(s.get("run", "")) for s in job["steps"])
    assert 'cosign sign --yes "$IMAGE_REF"' in runs and "cosign verify \\" in runs
    # P13-13 (W1) : le SBOM est attesté par le workflow et revérifié contre son identité exacte.
    assert 'cosign attest --yes --type spdxjson --predicate "$sbom" "$IMAGE_REF"' in runs
    assert "cosign verify-attestation --type spdxjson" in runs
    sbom_name = "Vérifier le SBOM SPDX signé (auto-contrôle)"
    sbom_check = next(s for s in job["steps"] if s.get("name") == sbom_name)
    assert "release-images.yml@" in sbom_check["env"]["WORKFLOW_IDENTITY"]
    assert '--certificate-identity "$WORKFLOW_IDENTITY"' in sbom_check["run"]
