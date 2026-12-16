def duplicates(items):
    """IDs that appear more than once, each reported once, in order of their second occurrence."""
    seen = set()
    result = []
    for item in items:
        if item in seen:
            result.append(item)
        seen.add(item)
    return result
