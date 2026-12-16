def chunk_count(n, size):
    """Number of chunks of at most `size` items needed for n items."""
    if size < 1:
        raise ValueError("size must be at least 1")
    return n // size
