DEFAULT_TIMEOUT = 30


def get_timeout(config):
    """Timeout in seconds from a config mapping."""
    return config.get("timeout") or DEFAULT_TIMEOUT
