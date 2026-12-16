# Tags leak between calls

`add_tag(tag)` called twice without a `tags` argument returns both tags. Each call without `tags` must start from an empty list. Passing an explicit list must still append to that list and return it.
