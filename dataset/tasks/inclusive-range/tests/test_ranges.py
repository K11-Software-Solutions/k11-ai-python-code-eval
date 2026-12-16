import pytest

from ranges import in_range


def test_upper_bound_is_inclusive():
    assert in_range(5, 1, 5)


def test_lower_bound_is_inclusive():
    assert in_range(1, 1, 5)


def test_inside():
    assert in_range(3, 1, 5)


def test_below():
    assert not in_range(0, 1, 5)


def test_above():
    assert not in_range(6, 1, 5)


def test_inverted_bounds():
    with pytest.raises(ValueError):
        in_range(1, 5, 1)
