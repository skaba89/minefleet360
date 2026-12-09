from datetime import UTC, datetime, timedelta

from app.iot.models import IoTWheelMeasurement
from app.iot.review_evaluation import evaluate_measurement
from app.iot.wheel_review_rules import ReviewLimits

NOW = datetime(2026, 12, 9, tzinfo=UTC)


def test_evaluation_preserves_provenance_and_freshness() -> None:
    measurement = IoTWheelMeasurement(
        source_kind="PHYSICAL", measured_at=NOW, received_at=NOW, pressure_kpa=500
    )

    policy_limits = ReviewLimits(600, 1000, 100)

    def evaluate() -> tuple[str, ...]:
        return evaluate_measurement(
            measurement,
            limits=policy_limits,
            evaluated_at=NOW,
            maximum_age=timedelta(minutes=5),
            future_tolerance=timedelta(seconds=5),
        )

    assert evaluate() == ("LOW_PRESSURE",)
    measurement.received_at = NOW - timedelta(hours=1)
    measurement.measured_at = NOW - timedelta(hours=1)
    assert evaluate() == ("SIGNAL_REVIEW",)
    measurement.source_kind = "SIMULATED"
    assert evaluate() == ()
