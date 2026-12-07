from datetime import UTC, datetime, timedelta

from app.iot.predictive_quality import eligible_physical_observation

NOW = datetime(2026, 12, 7, tzinfo=UTC)


def test_physical_observation_cutoff() -> None:
    def eligible(source: str, received: datetime, pressure: float | None) -> bool:
        return eligible_physical_observation(
            source_kind=source,
            measured_at=NOW - timedelta(minutes=1),
            received_at=received,
            cutoff=NOW,
            pressure_kpa=pressure,
            temperature_c=None,
        )

    assert eligible("PHYSICAL", NOW, 800)
    assert eligible("PHYSICAL", NOW, 0)
    assert not eligible("SIMULATED", NOW, 800)
    assert not eligible("PHYSICAL", NOW + timedelta(seconds=1), 800)
    assert not eligible("PHYSICAL", NOW - timedelta(minutes=2), 800)
    assert not eligible("PHYSICAL", NOW.replace(tzinfo=None), 800)
    assert not eligible("PHYSICAL", NOW, None)
    assert not eligible("PHYSICAL", NOW, float("nan"))
    assert not eligible("PHYSICAL", NOW, 3001)
