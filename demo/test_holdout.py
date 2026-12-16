from units import minutes_to_seconds


def test_quarter_minutes():
    assert minutes_to_seconds(0.25) == 15
