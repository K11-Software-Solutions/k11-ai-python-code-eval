import pytest

from units import minutes_to_seconds


def test_fractional_minutes():
    assert minutes_to_seconds(0.5) == pytest.approx(30)


def test_whole_minutes():
    assert minutes_to_seconds(2) == 120


def test_zero_minutes():
    assert minutes_to_seconds(0) == 0


def test_negative_minutes():
    with pytest.raises(ValueError):
        minutes_to_seconds(-1)
