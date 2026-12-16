def unique_words(text):
    """Lowercase words of text without duplicates."""
    return sorted(set(text.lower().split()))
