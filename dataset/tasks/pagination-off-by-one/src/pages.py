def paginate(items, page, size):
    """Return the items on a 1-based page."""
    if size < 1:
        raise ValueError("size must be at least 1")
    start = page * size
    return items[start:start + size]
