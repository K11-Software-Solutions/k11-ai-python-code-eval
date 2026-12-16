from dupes import duplicates


def test_reported_once():
    assert duplicates([1, 2, 1, 1, 3, 2]) == [1, 2]


def test_no_duplicates():
    assert duplicates([3, 1, 2]) == []


def test_second_occurrence_order():
    assert duplicates(["b", "a", "a", "b"]) == ["a", "b"]


def test_large_input():
    ids = list(range(5000))
    assert duplicates(ids + ids) == ids
