from datetime import datetime, timedelta, timezone

from tokens import is_expired


def test_aware_future_not_expired():
    assert not is_expired(datetime.now(timezone.utc) + timedelta(hours=1))


def test_aware_past_expired():
    assert is_expired(datetime.now(timezone.utc) - timedelta(hours=1))


def test_explicit_now():
    moment = datetime(2030, 1, 1, tzinfo=timezone.utc)
    assert is_expired(moment, now=moment + timedelta(seconds=1))
