from datetime import datetime


def is_expired(expires_at, now=None):
    """True when expires_at is in the past."""
    now = now or datetime.utcnow()
    return expires_at <= now
