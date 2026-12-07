from datetime import UTC, datetime, timedelta

import pytest

from app.iot.binding_window import BindingWindow

START = datetime(2026, 12, 7, tzinfo=UTC)
END = START + timedelta(hours=1)


def test_half_open_interval() -> None:
    first = BindingWindow(START, END)
    second = BindingWindow(END)
    assert first.contains(START)
    assert not first.contains(END)
    assert second.contains(END)
    assert not first.overlaps(second)
    assert not second.overlaps(first)
    assert first.overlaps(BindingWindow(START))
    assert BindingWindow(START).overlaps(second)


def test_invalid_interval() -> None:
    with pytest.raises(ValueError):
        BindingWindow(START, START)
    with pytest.raises(ValueError):
        BindingWindow(START.replace(tzinfo=None))
    with pytest.raises(ValueError):
        BindingWindow(START).contains(START.replace(tzinfo=None))
