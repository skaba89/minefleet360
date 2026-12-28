"""Double authentification TOTP (C-03, SEC-04) : enrôlement doux, connexion en deux étapes, secours."""

import base64
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core import totp
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.email import MemoryEmailSender
from tests.conftest import API, PASSWORD, Account, Api, TenantFixture, bearer


class OffsetClock:
    def __init__(self, offset: timedelta) -> None:
        self.offset = offset

    def now(self) -> datetime:
        return SystemClock().now() + self.offset


def _secret(setup: dict[str, str]) -> bytes:
    raw = setup["secret"]
    return base64.b32decode(raw + "=" * (-len(raw) % 8))


def _code(secret: bytes, offset: timedelta = timedelta(0)) -> str:
    return totp.code_at(secret, totp.step_at(datetime.now(UTC) + offset))


def _login(client: TestClient, t: TenantFixture, email: str):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/auth/login", json={"workspace_code": t.code, "email": email, "password": PASSWORD}
    )


def _enroll(
    client: TestClient, headers: dict[str, str], *, used_code: list[str] | None = None
) -> tuple[bytes, list[str]]:
    setup = client.post(f"{API}/me/mfa/setup", headers=headers, json={"password": PASSWORD})
    assert setup.status_code == 200, setup.text
    secret = _secret(setup.json())
    enrollment_code = _code(secret)
    confirmed = client.post(f"{API}/me/mfa/confirm", headers=headers, json={"code": enrollment_code})
    assert confirmed.status_code == 200, confirmed.text
    if used_code is not None:
        used_code.append(enrollment_code)
    return secret, confirmed.json()["recovery_codes"]


def _verify(client: TestClient, t: TenantFixture, email: str, code: str):  # type: ignore[no-untyped-def]
    challenge = _login(client, t, email)
    assert challenge.status_code == 200 and challenge.json()["mfa_required"] is True, challenge.text
    return client.post(
        f"{API}/auth/mfa/verify", json={"mfa_token": challenge.json()["mfa_token"], "code": code}
    )


def test_soft_enrollment_limits_a_sensitive_role_to_its_account(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    dispatcher = api.user(t, "DISPATCHER", "SITE", "S1")
    other_session = api.login(t.code, hr.email)
    # Comptes créés par l'administrateur avant l'obligation (lui-même sans second facteur).
    monkeypatch.setattr(get_settings(), "mfa_enforcement", "enroll")
    blocked = client.get(f"{API}/drivers", headers=hr.headers)
    assert (blocked.status_code, blocked.json()["code"]) == (403, "MFA_ENROLLMENT_REQUIRED")
    me = client.get(f"{API}/me", headers=hr.headers).json()
    assert me["mfa_enrollment_required"] is True and me["mfa_enabled"] is False
    status = client.get(f"{API}/me/mfa", headers=hr.headers).json()
    assert status == {"enabled": False, "required": True, "enabled_at": None, "recovery_codes_remaining": 0}
    # Un rôle non concerné (dispatcher) n'est pas bloqué.
    assert client.get(f"{API}/drivers", headers=dispatcher.headers).status_code == 200

    setup = client.post(f"{API}/me/mfa/setup", headers=hr.headers, json={"password": PASSWORD})
    assert setup.headers["Cache-Control"] == "no-store"
    assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")
    wrong = client.post(f"{API}/me/mfa/confirm", headers=hr.headers, json={"code": "000000"})
    assert (wrong.status_code, wrong.json()["code"]) == (401, "MFA_CODE_INVALID")
    secret = _secret(setup.json())
    confirmed = client.post(f"{API}/me/mfa/confirm", headers=hr.headers, json={"code": _code(secret)})
    assert confirmed.status_code == 200
    assert len(confirmed.json()["recovery_codes"]) == 10
    # La session qui a prouvé le second facteur continue ; l'autre (mot de passe seul) est fermée.
    assert client.get(f"{API}/drivers", headers=hr.headers).status_code == 200
    assert client.get(f"{API}/me", headers=other_session).status_code == 401
    again = client.post(f"{API}/me/mfa/setup", headers=hr.headers, json={"password": PASSWORD})
    assert (again.status_code, again.json()["code"]) == (409, "MFA_ALREADY_ENABLED")


def test_login_requires_second_factor_and_refuses_replay(client: TestClient, api: Api) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    enrollment_codes: list[str] = []
    secret, _ = _enroll(client, hr.headers, used_code=enrollment_codes)

    challenge = _login(client, t, hr.email)
    body = challenge.json()
    assert challenge.status_code == 200 and "access_token" not in body and body["expires_in"] == 300
    assert "mf_refresh" not in challenge.headers.get(
        "set-cookie", ""
    )  # aucune session sur le mot de passe seul
    # Le jeton de défi n'est pas un jeton d'accès.
    assert client.get(f"{API}/me", headers=bearer(body["mfa_token"])).status_code == 401

    # Le code de l'enrôlement (même pas de 30 s) ne peut pas être rejoué.
    replay = client.post(
        f"{API}/auth/mfa/verify", json={"mfa_token": body["mfa_token"], "code": enrollment_codes[0]}
    )
    assert (replay.status_code, replay.json()["code"]) == (401, "MFA_CODE_INVALID")
    # Pas suivant : dans la fenêtre de tolérance (dérive d'horloge du téléphone) et jamais utilisé.
    ok = client.post(
        f"{API}/auth/mfa/verify",
        json={"mfa_token": body["mfa_token"], "code": _code(secret, timedelta(seconds=30))},
    )
    assert ok.status_code == 200, ok.text
    assert "mf_refresh=" in ok.headers["set-cookie"]
    assert client.get(f"{API}/drivers", headers=bearer(ok.json()["access_token"])).status_code == 200
    # Cookie transmis explicitement : il est « Secure » en CI et le client de test parle en http.
    refreshed = client.post(f"{API}/auth/refresh", cookies={"mf_refresh": ok.cookies["mf_refresh"]})
    client.cookies.clear()
    assert refreshed.status_code == 200  # session marquée otp : le rafraîchissement reste possible

    events = client.get(
        f"{API}/audit-events", headers=t.admin.headers, params={"action": "auth.mfa_verify"}
    ).json()["items"]
    assert {(e["outcome"], e["reason"]) for e in events} >= {
        ("FAILURE", "MFA_CODE_INVALID"),
        ("SUCCESS", "TOTP"),
    }
    assert all("secret" not in str(e).lower() for e in events)


def test_recovery_code_is_single_use(client: TestClient, api: Api) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    _, codes = _enroll(client, hr.headers)
    first = _verify(client, t, hr.email, codes[0].lower())
    assert first.status_code == 200, first.text
    reused = _verify(client, t, hr.email, codes[0])
    assert (reused.status_code, reused.json()["code"]) == (401, "MFA_CODE_INVALID")
    status = client.get(f"{API}/me/mfa", headers=bearer(first.json()["access_token"])).json()
    assert status["recovery_codes_remaining"] == 9


def test_second_factor_brute_force_is_rate_limited(client: TestClient, api: Api) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    _enroll(client, hr.headers)
    token = _login(client, t, hr.email).json()["mfa_token"]
    statuses = [
        client.post(f"{API}/auth/mfa/verify", json={"mfa_token": token, "code": f"{n:06d}"}).status_code
        for n in range(get_settings().login_max_failures + 1)
    ]
    assert statuses[-1] == 429 and set(statuses[:-1]) == {401}


def test_expired_or_forged_challenge_is_refused(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    secret, _ = _enroll(client, hr.headers)
    token = _login(client, t, hr.email).json()["mfa_token"]
    monkeypatch.setattr(client.app.state, "clock", OffsetClock(timedelta(minutes=6)))  # type: ignore[attr-defined]
    late = client.post(
        f"{API}/auth/mfa/verify", json={"mfa_token": token, "code": _code(secret, timedelta(minutes=6))}
    )
    assert (late.status_code, late.json()["code"]) == (401, "MFA_CODE_INVALID")
    forged = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": token[:-4] + "AAAA", "code": "123456"})
    assert forged.status_code == 401


def test_admin_resets_a_lost_second_factor(client: TestClient, api: Api) -> None:
    t, other = api.tenant(), api.tenant()
    hr = api.user(t, "HR")
    _enroll(client, hr.headers)
    url = f"{API}/users/{hr.user_id}"
    version = client.get(url, headers=t.admin.headers).headers["ETag"]
    foreign = client.post(f"{url}/reset-mfa", headers={**other.admin.headers, "If-Match": version})
    assert foreign.status_code == 404  # utilisateur d'une autre société : indiscernable d'un inexistant
    reset = client.post(f"{url}/reset-mfa", headers={**t.admin.headers, "If-Match": version})
    assert reset.status_code == 200, reset.text
    assert client.get(f"{API}/me", headers=hr.headers).status_code == 401  # sessions fermées
    fresh = _login(client, t, hr.email)
    assert "access_token" in fresh.json()  # plus de défi : réenrôlement à la prochaine connexion
    me_url = f"{API}/users/{t.admin.user_id}"
    self_reset = client.post(
        f"{me_url}/reset-mfa",
        headers={**t.admin.headers, "If-Match": client.get(me_url, headers=t.admin.headers).headers["ETag"]},
    )
    assert self_reset.status_code == 422
    events = client.get(f"{API}/audit-events", headers=t.admin.headers, params={"action": "user.mfa_reset"})
    assert events.json()["total"] == 1


def test_disable_only_for_optional_roles(client: TestClient, api: Api) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    secret, _ = _enroll(client, hr.headers)
    refused = client.post(
        f"{API}/me/mfa/disable", headers=hr.headers, json={"password": PASSWORD, "code": _code(secret)}
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "MFA_REQUIRED_FOR_ROLE")
    dispatcher: Account = api.user(t, "DISPATCHER", "SITE", "S1")
    enrollment_codes: list[str] = []
    d_secret, _ = _enroll(client, dispatcher.headers, used_code=enrollment_codes)
    bad_password = client.post(
        f"{API}/me/mfa/disable", headers=dispatcher.headers, json={"password": "faux", "code": "000000"}
    )
    bad_code = client.post(
        f"{API}/me/mfa/disable", headers=dispatcher.headers, json={"password": PASSWORD, "code": "000000"}
    )
    # Même réponse que le mot de passe ou le code soit faux (aucun oracle sur le mot de passe).
    assert bad_password.status_code == bad_code.status_code == 401
    assert bad_password.json()["code"] == bad_code.json()["code"] == "INVALID_CREDENTIALS"
    # Le code de l'enrôlement est déjà consommé : il faut le pas suivant (anti-rejeu).
    replay = client.post(
        f"{API}/me/mfa/disable",
        headers=dispatcher.headers,
        json={"password": PASSWORD, "code": enrollment_codes[0]},
    )
    assert replay.status_code == 401
    del d_secret


def test_secret_is_never_stored_in_clear(client: TestClient, api: Api) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    setup = client.post(f"{API}/me/mfa/setup", headers=hr.headers, json={"password": PASSWORD}).json()
    client.post(f"{API}/me/mfa/confirm", headers=hr.headers, json={"code": _code(_secret(setup))})
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    with engine.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
        row = conn.execute(
            text(
                "SELECT mfa_secret_encrypted, mfa_recovery_hashes FROM user_account"
                " WHERE user_account_id = :u"
            ),
            {"u": str(hr.user_id)},
        ).one()
    engine.dispose()
    assert _secret(setup) not in bytes(row.mfa_secret_encrypted)
    assert setup["secret"].encode() not in bytes(row.mfa_secret_encrypted)
    assert len(row.mfa_recovery_hashes) == 10 and all(len(h) == 32 for h in row.mfa_recovery_hashes)


def test_ops_command_resets_platform_admin_second_factor(client: TestClient, api: Api) -> None:
    """Dernier recours : aucun compte au-dessus du PLATFORM_ADMIN ne peut lui retirer son second facteur."""
    from app.cli import main
    from tests.conftest import PLATFORM_EMAIL

    headers = api.platform()
    secret, _ = _enroll(client, headers)
    challenge = client.post(
        f"{API}/auth/platform/login", json={"email": PLATFORM_EMAIL, "password": PASSWORD}
    )
    assert challenge.json()["mfa_required"] is True
    assert main(["reset-platform-mfa", "--email", PLATFORM_EMAIL]) == 0
    assert client.get(f"{API}/me", headers=headers).status_code == 401  # sessions fermées
    fresh = client.post(f"{API}/auth/platform/login", json={"email": PLATFORM_EMAIL, "password": PASSWORD})
    assert "access_token" in fresh.json()
    api._platform = bearer(fresh.json()["access_token"])  # session partagée du harnais
    assert main(["reset-platform-mfa", "--email", PLATFORM_EMAIL]) == 3  # plus rien à retirer
    del secret


def test_ops_command_unlocks_sole_tenant_admin_only(client: TestClient, api: Api) -> None:
    """E4 : seul TENANT_ADMIN sans facteur débloqué par l'exploitation ; refusé s'il existe un autre admin."""
    from app.cli import main

    t = api.tenant()
    _enroll(client, t.admin.headers)
    assert _login(client, t, t.admin.email).json()["mfa_required"] is True
    base = ["reset-tenant-admin-mfa", "--tenant", t.code, "--email", t.admin.email]
    assert main([*base, "--reference", "x"]) == 2  # référence de support obligatoire
    unknown = ["reset-tenant-admin-mfa", "--tenant", "inconnue-e4", "--email", t.admin.email]
    assert main([*unknown, "--reference", "SUP-1"]) == 3
    hse = api.user(t, "HSE")
    not_admin = ["reset-tenant-admin-mfa", "--tenant", t.code, "--email", hse.email]
    assert main([*not_admin, "--reference", "SUP-1"]) == 3

    second = api.user(t, "TENANT_ADMIN")
    assert main([*base, "--reference", "SUP-1"]) == 4  # l'autre administrateur passe par l'API
    assert _login(client, t, t.admin.email).json()["mfa_required"] is True

    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
        conn.execute(
            text(
                "UPDATE user_role_assignment SET revoked_at = now(), revoked_by = :by"
                " WHERE user_account_id = :u"
            ),
            {"u": str(second.user_id), "by": str(t.admin.user_id)},
        )
    assert main([*base, "--reference", "SUP-1"]) == 0
    assert client.get(f"{API}/me", headers=t.admin.headers).status_code == 401  # sessions fermées
    fresh = _login(client, t, t.admin.email).json()
    assert "access_token" in fresh and not fresh.get("mfa_required")
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
        audit = conn.execute(
            text(
                "SELECT actor_kind, reason FROM audit_event"
                " WHERE tenant_id = :t AND action = 'user.mfa_reset' AND entity_id = :u"
            ),
            {"t": str(t.tenant_id), "u": str(t.admin.user_id)},
        ).one()
    engine.dispose()
    assert audit.actor_kind == "SYSTEM"
    assert audit.reason.startswith("OPS_CLI:") and audit.reason.endswith(":SUP-1")
    assert main([*base, "--reference", "SUP-1"]) == 3  # plus rien à retirer


def test_challenge_is_void_after_password_change(client: TestClient, api: Api) -> None:
    """Un défi obtenu avec l'ancien mot de passe ne vaut plus après un changement de mot de passe."""
    t = api.tenant()
    hr = api.user(t, "HR")
    secret, _ = _enroll(client, hr.headers)
    token = _login(client, t, hr.email).json()["mfa_token"]
    changed = client.post(
        f"{API}/me/password",
        headers=hr.headers,
        json={"current_password": PASSWORD, "new_password": "Nouveau-mot-de-passe-2026"},
    )
    assert changed.status_code == 204, changed.text
    stale = client.post(
        f"{API}/auth/mfa/verify", json={"mfa_token": token, "code": _code(secret, timedelta(seconds=30))}
    )
    assert (stale.status_code, stale.json()["code"]) == (401, "MFA_CODE_INVALID")


def test_enrollment_requires_the_password(client: TestClient, api: Api) -> None:
    """Revue MFA-R-01 : un jeton d'accès volé ne suffit pas à enrôler un téléphone tiers."""
    t = api.tenant()
    hr = api.user(t, "HR")
    missing = client.post(f"{API}/me/mfa/setup", headers=hr.headers, json={})
    assert missing.status_code == 422
    wrong = client.post(f"{API}/me/mfa/setup", headers=hr.headers, json={"password": "faux-mot-de-passe"})
    assert (wrong.status_code, wrong.json()["code"]) == (401, "INVALID_CREDENTIALS")
    assert client.get(f"{API}/me/mfa", headers=hr.headers).json()["enabled"] is False


def test_security_notices_are_emailed(client: TestClient, api: Api, outbox: MemoryEmailSender) -> None:
    """Activation et retrait du second facteur : l'utilisateur est prévenu (revue MFA-R-01/R-04)."""
    t = api.tenant()
    hr = api.user(t, "HR")
    _enroll(client, hr.headers)
    url = f"{API}/users/{hr.user_id}"
    version = client.get(url, headers=t.admin.headers).headers["ETag"]
    assert (
        client.post(f"{url}/reset-mfa", headers={**t.admin.headers, "If-Match": version}).status_code == 200
    )
    notices = [m for m in outbox.outbox if m.to == hr.email and m.kind == "SECURITY_NOTICE"]
    assert len(notices) == 2
    assert "activée" in notices[0].body and "administrateur vient de retirer" in notices[1].body


def test_parallel_guesses_do_not_exceed_the_limit(client: TestClient, api: Api) -> None:
    """Revue MFA-R-02 : des essais simultanés sont sérialisés et comptés, le plafond tient."""
    import threading

    t = api.tenant()
    hr = api.user(t, "HR")
    _enroll(client, hr.headers)
    token = _login(client, t, hr.email).json()["mfa_token"]
    barrier = threading.Barrier(12)
    statuses: list[int] = []

    def guess(n: int) -> None:
        barrier.wait(timeout=10)
        resp = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": token, "code": f"{n:06d}"})
        statuses.append(resp.status_code)

    threads = [threading.Thread(target=guess, args=(n,)) for n in range(12)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert statuses.count(401) <= get_settings().login_max_failures
    assert statuses.count(429) >= 12 - get_settings().login_max_failures


def test_failed_sensitive_operations_are_audited(client: TestClient, api: Api) -> None:
    """P10-B : deviner le mot de passe ou le code depuis une session ouverte laisse une trace."""
    t = api.tenant()
    user = api.user(t, "DISPATCHER", "SITE", "S1")

    def reasons(action: str) -> list[str]:
        events = client.get(f"{API}/audit-events", headers=t.admin.headers, params={"action": action})
        assert events.status_code == 200, events.text
        return [e["reason"] for e in events.json()["items"] if e["outcome"] == "FAILURE"]

    setup = client.post(f"{API}/me/mfa/setup", headers=user.headers, json={"password": "faux-mot-de-passe"})
    assert setup.status_code == 401
    assert reasons("user.mfa_setup_start") == ["INVALID_CREDENTIALS"]
    started = client.post(f"{API}/me/mfa/setup", headers=user.headers, json={"password": PASSWORD})
    assert started.status_code == 200
    confirm = client.post(f"{API}/me/mfa/confirm", headers=user.headers, json={"code": "000000"})
    assert confirm.json()["code"] == "MFA_CODE_INVALID"
    assert reasons("user.mfa_enable") == ["MFA_CODE_INVALID"]
    _enroll(client, user.headers)
    recovery = client.post(f"{API}/me/mfa/recovery-codes", headers=user.headers, json={"code": "000000"})
    assert recovery.json()["code"] == "MFA_CODE_INVALID"
    assert reasons("user.mfa_recovery_regenerate") == ["MFA_CODE_INVALID"]
    disable = client.post(
        f"{API}/me/mfa/disable", headers=user.headers, json={"password": "faux", "code": "000000"}
    )
    assert disable.status_code == 401
    assert reasons("user.mfa_disable") == ["INVALID_CREDENTIALS"]
    assert client.get(f"{API}/me/mfa", headers=user.headers).json()["enabled"] is True
