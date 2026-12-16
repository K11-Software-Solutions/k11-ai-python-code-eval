# Emails with spaces or upper-case domains are rejected

`normalize_email("  Bob@Example.COM ")` raises `ValueError`. Normalization must strip surrounding whitespace and lowercase the domain, but keep the local part (before `@`) as typed. A value without exactly one `@` still raises `ValueError`.
