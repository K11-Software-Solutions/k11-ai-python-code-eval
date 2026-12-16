from words import unique_words


def test_first_seen_order():
    assert unique_words("pear apple pear fig apple kiwi") == ["pear", "apple", "fig", "kiwi"]


def test_lowercases():
    assert sorted(unique_words("A a B")) == ["a", "b"]


def test_empty():
    assert unique_words("") == []
