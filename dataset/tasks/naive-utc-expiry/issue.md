# Expiry check crashes on aware datetimes

`is_expired(expires_at)` raises `TypeError: can't compare offset-naive and offset-aware datetimes` for a timezone-aware `expires_at`. Expiry times are always timezone-aware UTC. When `now` is passed, it is used instead of the current time.
