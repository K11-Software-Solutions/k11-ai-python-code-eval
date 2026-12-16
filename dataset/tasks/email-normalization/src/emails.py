def normalize_email(value):
    """Return a canonical form of an email address."""
    if value.count("@") != 1 or value != value.strip():
        raise ValueError(f"invalid email: {value!r}")
    local, domain = value.split("@")
    if domain != domain.lower():
        raise ValueError(f"invalid email: {value!r}")
    return f"{local}@{domain}"
