# Timeout of zero is replaced by the default

`get_timeout({"timeout": 0})` returns `30`. An explicit timeout of `0` means "no wait" and must be returned as `0`. A missing timeout still defaults to `30`.
