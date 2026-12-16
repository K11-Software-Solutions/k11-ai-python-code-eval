import pytest

from config import ConfigError, load_config


def test_malformed_json_raises():
    with pytest.raises(ConfigError):
        load_config("{bad json")


def test_valid_json():
    assert load_config('{"debug": true}') == {"debug": True}


def test_blank_is_empty():
    assert load_config("   ") == {}
