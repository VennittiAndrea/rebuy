"""Tests for search-config validation."""

import pytest
from build_urls import ConfigError, load_config


def write(tmp_path, text):
    path = tmp_path / "search.yaml"
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize(
    "value,expected",
    [("true", True), ("false", False), ('"mock"', "mock"),
     ("yes", True), ("on", True)],  # YAML spells booleans several ways
)
def test_notify_accepts_its_three_states(tmp_path, value, expected):
    config = load_config(write(tmp_path, f"name: x\nnotify: {value}\n"))
    assert config["notify"] == expected


@pytest.mark.parametrize("value", ['"telegram"', "1", '"Mock"', '"true"', "[]"])
def test_notify_rejects_anything_else(tmp_path, value):
    """A typo must not silently mean 'off' -- that looks like a working setup
    that never notifies."""
    with pytest.raises(ConfigError, match="'notify' must be"):
        load_config(write(tmp_path, f"name: x\nnotify: {value}\n"))


def test_notify_defaults_to_off(tmp_path):
    assert load_config(write(tmp_path, "name: x\n"))["notify"] is False


def test_unknown_key_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="unknown key"):
        load_config(write(tmp_path, "name: x\nnotifyy: true\n"))


@pytest.mark.parametrize("value,expected", [("true", True), ("false", False), ("yes", True)])
def test_content_match_all_is_a_boolean(tmp_path, value, expected):
    config = load_config(write(tmp_path, f"name: x\ncontent_match_all: {value}\n"))
    assert config["content_match_all"] is expected


@pytest.mark.parametrize("value", ['"all"', '"any"', "1", "[]"])
def test_content_match_all_rejects_non_booleans(tmp_path, value):
    """Caught at config load, not when the filter runs -- otherwise it wastes a
    whole run of fetching before anyone notices. `1` is rejected too, since
    Python would otherwise read it as true."""
    with pytest.raises(ConfigError, match="'content_match_all' must be"):
        load_config(write(tmp_path, f"name: x\ncontent_match_all: {value}\n"))


def test_content_match_all_defaults_to_false(tmp_path):
    assert load_config(write(tmp_path, "name: x\n"))["content_match_all"] is False
