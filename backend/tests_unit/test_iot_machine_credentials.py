from app.iot.machine_credentials import issue_machine_credential, verify_machine_credential


def test_machine_credential_roundtrip() -> None:
    secret, verifier = issue_machine_credential()
    assert len(secret) == 43
    assert len(verifier) == 64
    assert secret != verifier
    assert verify_machine_credential(secret, verifier)


def test_machine_credentials_are_distinct() -> None:
    first, verifier = issue_machine_credential()
    second, _ = issue_machine_credential()
    assert first != second
    assert not verify_machine_credential(second, verifier)


def test_reject_malformed_credentials() -> None:
    secret, verifier = issue_machine_credential()
    for malformed in ("", "a" * 42, "a" * 44, "é" * 43):
        assert not verify_machine_credential(malformed, verifier)
    assert not verify_machine_credential(secret, "x" * 64)
