import pytest

from pages import paginate


def test_first_page_starts_at_first_item():
    assert paginate(list(range(10)), 1, 3) == [0, 1, 2]


def test_last_page_is_partial():
    assert paginate(list(range(7)), 3, 3) == [6]


def test_empty_items():
    assert paginate([], 2, 5) == []


def test_invalid_size():
    with pytest.raises(ValueError):
        paginate([1], 1, 0)
