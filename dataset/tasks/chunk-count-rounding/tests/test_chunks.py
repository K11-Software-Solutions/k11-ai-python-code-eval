import pytest

from chunks import chunk_count


def test_remainder_needs_extra_chunk():
    assert chunk_count(10, 3) == 4


def test_single_partial_chunk():
    assert chunk_count(1, 5) == 1


def test_exact_division():
    assert chunk_count(9, 3) == 3


def test_zero_items():
    assert chunk_count(0, 4) == 0


def test_invalid_size():
    with pytest.raises(ValueError):
        chunk_count(5, 0)
