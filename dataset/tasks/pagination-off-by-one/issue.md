# First page skips items

`paginate(items, page, size)` uses 1-based page numbers, but page 1 skips the first `size` items and the last partial page is empty. Page 1 must start at the first item, and the last page may be shorter than `size`. A page size below 1 raises `ValueError`.
