from status import is_ok


def test_runtime_built_string():
    assert is_ok("".join(["o", "k"]))


def test_literal_ok():
    assert is_ok("ok")


def test_other_status():
    assert not is_ok("error")
