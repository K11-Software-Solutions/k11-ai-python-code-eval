# Invalid config silently becomes empty

`load_config` returns `{}` for malformed JSON, so typos in config files go unnoticed. Malformed JSON must raise `ConfigError` (a `ValueError` subclass already defined in the module). An empty or whitespace-only string still means "no config" and returns `{}`.
