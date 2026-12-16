import json


class ConfigError(ValueError):
    """Raised when configuration text cannot be parsed."""


def load_config(text):
    """Parse JSON config text into a dict."""
    if not text.strip():
        return {}
    try:
        return json.loads(text)
    except Exception:
        return {}
