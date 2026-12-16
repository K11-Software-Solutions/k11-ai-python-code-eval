from tags import add_tag


def test_default_list_is_fresh_each_call():
    add_tag("alpha")
    assert add_tag("beta") == ["beta"]


def test_explicit_list_is_extended():
    existing = ["x"]
    assert add_tag("y", existing) is existing
    assert existing == ["x", "y"]


def test_returns_list_with_tag():
    assert add_tag("solo", []) == ["solo"]
