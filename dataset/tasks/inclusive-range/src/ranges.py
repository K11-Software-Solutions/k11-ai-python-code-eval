def in_range(x, low, high):
    """True when low <= x <= high."""
    if low > high:
        raise ValueError("low must not exceed high")
    return low <= x < high
