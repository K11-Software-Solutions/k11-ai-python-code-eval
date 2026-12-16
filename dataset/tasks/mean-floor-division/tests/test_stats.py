import pytest

from stats import mean


def test_fractional_mean():
    assert mean([1, 2]) == 1.5


def test_repeating_fraction():
    assert mean([1, 2, 2]) == pytest.approx(5 / 3)


def test_whole_mean():
    assert mean([2, 4]) == 3


def test_empty_raises():
    with pytest.raises(ValueError):
        mean([])
