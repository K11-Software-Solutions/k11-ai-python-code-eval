import pytest

from emails import normalize_email


def test_strips_and_lowercases_domain():
    assert normalize_email("  Bob@Example.COM ") == "Bob@example.com"


def test_already_normal():
    assert normalize_email("ana@example.org") == "ana@example.org"


def test_missing_at():
    with pytest.raises(ValueError):
        normalize_email("example.org")


def test_two_ats():
    with pytest.raises(ValueError):
        normalize_email("a@b@c")
