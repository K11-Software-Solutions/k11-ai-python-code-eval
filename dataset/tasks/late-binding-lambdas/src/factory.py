def make_multipliers(count):
    """Return functions f_i(x) = x * i for i in range(count)."""
    return [lambda x: x * i for i in range(count)]
