# Chunk count drops the remainder

`chunk_count(10, 3)` returns `3`, but splitting 10 items into chunks of 3 needs 4 chunks. `chunk_count(n, size)` must round up, return `0` for `n == 0`, and raise `ValueError` when `size` is below 1.
