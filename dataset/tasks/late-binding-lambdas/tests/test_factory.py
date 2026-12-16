from factory import make_multipliers


def test_each_function_keeps_its_factor():
    funcs = make_multipliers(3)
    assert [f(10) for f in funcs] == [0, 10, 20]


def test_count():
    assert len(make_multipliers(4)) == 4


def test_empty():
    assert make_multipliers(0) == []
