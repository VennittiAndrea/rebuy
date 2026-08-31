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
