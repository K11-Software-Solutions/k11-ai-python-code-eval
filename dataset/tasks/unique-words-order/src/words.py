def unique_words(text):
    """Lowercase words of text without duplicates."""
    return list(set(text.lower().split()))
