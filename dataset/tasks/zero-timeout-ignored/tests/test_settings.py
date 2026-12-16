from settings import get_timeout


def test_zero_timeout_is_kept():
    assert get_timeout({"timeout": 0}) == 0


def test_missing_timeout_defaults():
    assert get_timeout({}) == 30


def test_explicit_timeout():
    assert get_timeout({"timeout": 5}) == 5
