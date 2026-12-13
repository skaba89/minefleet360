"""P04-C : propriétés pures du contrat d'ingestion machine IoT (sans base, sans matériel).

Les valeurs sont fictives ; elles ne représentent aucune mesure physique ni aucun
format constructeur. Les secrets sont générés à l'exécution.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.errors import AppError
from app.iot import machine_credentials
from app.iot.machine_credential_policy import credential_is_valid
from app.iot.machine_credentials import issue_machine_credential, verify_machine_credential
from app.iot.measurement_identity import measurement_digest
from app.iot.measurement_ingestion import prepare_measurement
from app.iot.measurement_replay import classify_replay
from app.iot.measurement_time import validate_measurement_time
from app.iot.measurements import WheelMeasurement
from app.iot.pressure_units import normalize_pressure
from app.iot.tpms_request import TpmsRequest

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def _tpms(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "external_event_id": "evt-contract-1",
        "measured_at": "2026-12-13T12:00:00Z",
        "pressure": 7.5,
        "unit": "bar",
    }
    body.update(overrides)
    return body


# --- 1. Identifiants machine -------------------------------------------------------------


def test_issued_credential_stores_only_a_sha256_verifier() -> None:
    secret, verifier = issue_machine_credential()
    other_secret, other_verifier = issue_machine_credential()
    assert len(secret) == 43 and len(verifier) == 64
    assert verifier == hashlib.sha256(secret.encode("ascii")).hexdigest()
    assert secret not in verifier and secret != verifier
    assert (secret, verifier) != (other_secret, other_verifier)
    assert verify_machine_credential(secret, verifier)
    assert not verify_machine_credential(other_secret, verifier)


@pytest.mark.parametrize(
    ("secret", "verifier"),
    [
        ("", "a" * 64),
        ("x" * 42, "a" * 64),
        ("x" * 44, "a" * 64),
        ("x" * 42 + "=", "a" * 64),
        ("x" * 43, "A" * 64),
        ("x" * 43, "a" * 63),
        ("x" * 43, ""),
    ],
)
def test_malformed_secret_or_verifier_is_refused(secret: str, verifier: str) -> None:
    assert verify_machine_credential(secret, verifier) is False


def test_verifier_comparison_is_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []
    original = machine_credentials.hmac.compare_digest

    def spy(left: str, right: str) -> bool:
        calls.append((left, right))
        return original(left, right)

    monkeypatch.setattr(machine_credentials.hmac, "compare_digest", spy)
    secret, verifier = issue_machine_credential()
    wrong, _ = issue_machine_credential()
    assert verify_machine_credential(secret, verifier)
    assert not verify_machine_credential(wrong, verifier)
    assert len(calls) == 2
    # Le secret brut n'est jamais comparé : seules des empreintes de même longueur le sont.
    assert all(len(left) == len(right) == 64 and secret not in (left, right) for left, right in calls)


def test_credential_validity_window() -> None:
    created, expires = NOW - timedelta(hours=1), NOW + timedelta(hours=1)
    valid = {"created_at": created, "expires_at": expires, "revoked_at": None}
    assert credential_is_valid(**valid, now=NOW)
    assert credential_is_valid(**valid, now=created)
    assert not credential_is_valid(**valid, now=expires)
    assert not credential_is_valid(**valid, now=created - timedelta(microseconds=1))
    assert not credential_is_valid(**{**valid, "revoked_at": NOW}, now=NOW)
    assert not credential_is_valid(**valid, now=NOW.replace(tzinfo=None))
    assert not credential_is_valid(**{**valid, "expires_at": expires.replace(tzinfo=None)}, now=NOW)
    offset = timezone(timedelta(hours=-5))
    assert credential_is_valid(**valid, now=NOW.astimezone(offset))


# --- 3. Fenêtre temporelle, identité et rejeu ------------------------------------------------


def _measurement(measured_at: datetime = NOW, **overrides: object) -> WheelMeasurement:
    return WheelMeasurement.model_validate(
        {
            "external_event_id": "evt-1",
            "measured_at": measured_at,
            "pressure_kpa": 750.0,
            "sensor_kind": "TPMS",
            **overrides,
        }
    )


def test_measurement_time_window() -> None:
    policy = {"future_tolerance": timedelta(seconds=30), "maximum_age": timedelta(hours=1)}
    validate_measurement_time(_measurement(NOW + timedelta(seconds=30)), NOW, **policy)
    validate_measurement_time(_measurement(NOW - timedelta(hours=1)), NOW, **policy)
    with pytest.raises(ValueError, match="future"):
        validate_measurement_time(_measurement(NOW + timedelta(seconds=31)), NOW, **policy)
    with pytest.raises(ValueError, match="too old"):
        validate_measurement_time(_measurement(NOW - timedelta(hours=1, seconds=1)), NOW, **policy)
    with pytest.raises(ValueError, match="timezone"):
        validate_measurement_time(_measurement(), NOW.replace(tzinfo=None), **policy)
    for invalid in (
        {"future_tolerance": timedelta(seconds=-1), "maximum_age": timedelta(hours=1)},
        {"future_tolerance": timedelta(0), "maximum_age": timedelta(0)},
    ):
        with pytest.raises(ValueError, match="policy"):
            validate_measurement_time(_measurement(), NOW, **invalid)


def test_digest_is_stable_across_offsets_and_detects_content_change() -> None:
    base = _measurement()
    shifted = _measurement(NOW.astimezone(timezone(timedelta(hours=2))))
    assert measurement_digest(base) == measurement_digest(shifted)
    assert measurement_digest(base) != measurement_digest(_measurement(pressure_kpa=751.0))
    assert measurement_digest(base) != measurement_digest(_measurement(temperature_c=40.0))
    assert measurement_digest(base) != measurement_digest(_measurement(external_event_id="evt-2"))


def test_replay_classification() -> None:
    tenant_id, sensor_id = uuid4(), uuid4()
    policy = {
        "tenant_id": tenant_id,
        "sensor_id": sensor_id,
        "registered_sensor_kind": "TPMS",
        "received_at": NOW,
        "future_tolerance": timedelta(seconds=5),
        "maximum_age": timedelta(minutes=5),
    }
    first = prepare_measurement(_measurement(), **policy)
    same = prepare_measurement(_measurement(), **policy)
    changed = prepare_measurement(_measurement(pressure_kpa=900.0), **policy)
    assert classify_replay(first, None) == "NEW"
    assert classify_replay(same, first) == "REPLAY"
    assert classify_replay(changed, first) == "CONFLICT"
    other_sensor = prepare_measurement(_measurement(), **{**policy, "sensor_id": uuid4()})
    with pytest.raises(ValueError, match="identity"):
        classify_replay(other_sensor, first)
    with pytest.raises(ValueError, match="sensor kind"):
        prepare_measurement(_measurement(), **{**policy, "registered_sensor_kind": "HUB_TEMPERATURE"})


# --- 4. Unités et validation -----------------------------------------------------------------

# 1 psi = 1 lbf/in² = 0,45359237 kg × 9,80665 m/s² / (0,0254 m)², définitions exactes.
_EXACT_PSI_KPA = Fraction("0.45359237") * Fraction("9.80665") / Fraction("0.0254") ** 2 / 1000


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (0, "kPa", Fraction(0)),
        (750, "kPa", Fraction(750)),
        (7.5, "bar", Fraction(750)),
        (30, "bar", Fraction(3000)),
        (100, "psi", 100 * _EXACT_PSI_KPA),
        (435, "psi", 435 * _EXACT_PSI_KPA),
    ],
)
def test_pressure_conversion_matches_exact_definitions(value: float, unit: str, expected: Fraction) -> None:
    result = normalize_pressure(value, unit)  # type: ignore[arg-type]
    assert abs(Fraction(result) - expected) <= Fraction(1, 10**9) * max(expected, 1)


@pytest.mark.parametrize(
    ("value", "unit"),
    [
        (float("nan"), "kPa"),
        (float("inf"), "bar"),
        (-1, "kPa"),
        (3000.001, "kPa"),
        (31, "bar"),
        (1e308, "bar"),
        (750, "KPA"),
        (750, "Pa"),
        (750, "mbar"),
    ],
)
def test_pressure_normalization_refuses_invalid_input(value: float, unit: str) -> None:
    with pytest.raises(ValueError):
        normalize_pressure(value, unit)  # type: ignore[arg-type]


def test_tpms_request_requires_an_explicit_unit() -> None:
    body = _tpms()
    del body["unit"]
    with pytest.raises(ValidationError):
        TpmsRequest.model_validate(body)
    for unit in ("", "KPA", "Pa", "mbar", None):
        with pytest.raises(ValidationError):
            TpmsRequest.model_validate(_tpms(unit=unit))


@pytest.mark.parametrize(
    "overrides",
    [
        {"pressure": "750"},
        {"pressure": True},
        {"pressure": [750]},
        {"pressure": None},
        {"temperature_c": "40"},
        {"temperature_c": False},
        {"pressure": float("nan")},
        {"pressure": float("inf")},
        {"temperature_c": float("nan")},
        {"pressure": -0.5},
        {"temperature_c": 351},
        {"temperature_c": -81},
        {"external_event_id": ""},
        {"external_event_id": "   "},
        {"external_event_id": "x" * 121},
        {"external_event_id": 42},
        {"measured_at": "2026-12-13T12:00:00"},
        {"measured_at": "pas une date"},
    ],
)
def test_tpms_request_refuses_wrong_type_non_finite_and_out_of_bounds(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TpmsRequest.model_validate(_tpms(**overrides))


@pytest.mark.parametrize("overrides", [{"pressure": 31, "unit": "bar"}, {"pressure": 1e308, "unit": "bar"}])
def test_tpms_request_refuses_converted_pressure_out_of_range_at_validation(
    overrides: dict[str, object],
) -> None:
    """Un dépassement après conversion est une erreur de validation (422), pas une exception tardive."""
    with pytest.raises(ValidationError):
        TpmsRequest.model_validate(_tpms(**overrides))


@pytest.mark.parametrize(
    "extra",
    [
        {"source_kind": "PHYSICAL"},
        {"tenant_id": str(uuid4())},
        {"site_id": str(uuid4())},
        {"sensor_id": str(uuid4())},
        {"gateway_id": str(uuid4())},
        {"pressure_kpa": 750},
        {"sensor_kind": "TPMS"},
    ],
)
def test_tpms_request_refuses_unknown_and_server_owned_fields(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TpmsRequest.model_validate(_tpms(**extra))


@pytest.mark.parametrize(
    "overrides",
    [
        {"pressure_kpa": "750"},
        {"pressure_kpa": True},
        {"temperature_c": "40", "sensor_kind": "COMBINED"},
        {"wheel_loose": "yes", "pressure_kpa": None, "sensor_kind": "WHEEL_LOOSENING"},
        {"wheel_loose": 1, "pressure_kpa": None, "sensor_kind": "WHEEL_LOOSENING"},
        {"source_kind": "PHYSICAL"},
    ],
)
def test_wheel_measurement_refuses_coerced_types_and_provenance(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _measurement(**overrides)


def test_tpms_request_normalizes_to_canonical_kpa() -> None:
    measurement = TpmsRequest.model_validate(_tpms()).to_measurement()
    assert measurement.pressure_kpa == 750.0
    assert measurement.sensor_kind == "TPMS"
    assert measurement.measured_at == NOW


# --- Décodage du corps brut (limite de taille, clés répétées, champs inconnus) ----------------


def _raw(**overrides: object) -> bytes:
    return json.dumps(_tpms(**overrides)).encode()


def test_tpms_payload_decoder_accepts_a_valid_body() -> None:
    from app.iot.tpms_request import decode_tpms_payload

    measurement = decode_tpms_payload(_raw())
    assert measurement.pressure_kpa == 750.0 and measurement.sensor_kind == "TPMS"


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"{}",
        b"[]",
        b"not json",
        b"\xff\xfe",
        b'{"external_event_id":"a","external_event_id":"b","measured_at":"2026-12-13T12:00:00Z",'
        b'"pressure":7.5,"unit":"bar"}',
        b'{"external_event_id":"a","measured_at":"2026-12-13T12:00:00Z","pressure":NaN,"unit":"bar"}',
        b'{"external_event_id":"a","measured_at":"2026-12-13T12:00:00Z","pressure":Infinity,"unit":"bar"}',
        b'{"external_event_id":"a","measured_at":"2026-12-13T12:00:00Z","pressure":"7.5","unit":"bar"}',
        b'{"external_event_id":"a","measured_at":"2026-12-13T12:00:00Z","pressure":7.5}',
    ],
)
def test_tpms_payload_decoder_refuses_hostile_bodies(payload: bytes) -> None:
    from app.iot.tpms_request import decode_tpms_payload

    with pytest.raises(AppError) as error:
        decode_tpms_payload(payload)
    assert (error.value.code, error.value.status) == ("VALIDATION_ERROR", 422)
    assert error.value.details is None


def test_tpms_payload_decoder_refuses_unknown_fields_and_oversized_bodies() -> None:
    from app.iot.tpms_request import MAX_TPMS_PAYLOAD_BYTES, decode_tpms_payload

    with pytest.raises(AppError) as unknown:
        decode_tpms_payload(_raw(tenant_id=str(uuid4())))
    assert unknown.value.code == "VALIDATION_ERROR"
    padding = "x" * MAX_TPMS_PAYLOAD_BYTES
    with pytest.raises(AppError) as oversized:
        decode_tpms_payload(_raw(note=padding))
    assert oversized.value.code == "VALIDATION_ERROR"
    deep = b"[" * 10_000 + b"]" * 10_000
    with pytest.raises(AppError):
        decode_tpms_payload(deep)
    with pytest.raises(AppError):
        decode_tpms_payload("{}")  # type: ignore[arg-type]
