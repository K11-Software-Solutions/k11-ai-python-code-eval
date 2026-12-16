# Range check excludes the upper bound

`in_range(5, 1, 5)` returns `False`. Both bounds are inclusive: `low <= x <= high`. If `low > high`, raise `ValueError`.
