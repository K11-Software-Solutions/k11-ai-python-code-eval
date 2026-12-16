# Status check fails for built strings

`is_ok(status)` returns `False` for the string `"ok"` when it was built at run time, for example read from a file. Any string equal to `"ok"` is OK, and everything else is not.
