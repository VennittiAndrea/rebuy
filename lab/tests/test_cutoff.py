"""Tests for the last_check marker and the recency cutoff."""

import json
from datetime import datetime

import pytest
from cutoff import (
    StateError,
    ad_date,
    drop_older_than,
    load_last_check,
    newest_date,
    save_last_check,
)

WHEN = datetime(2026, 8, 30, 21, 38, 26)


def ad(date, **over):
    base = {"id": "1", "title": "iPhone 17", "date": date}
    base.update(over)
    return base


# --------------------------------------------------------------------------
# Reading the marker
# --------------------------------------------------------------------------


def test_missing_file_says_how_to_fix_it(tmp_path):
    with pytest.raises(StateError, match="--init-state"):
        load_last_check(str(tmp_path / "nope.yaml"))


@pytest.mark.parametrize("content", ["nothing: 1\n", "last_check:\n", 'last_check: ""\n'])
def test_absent_marker_is_an_error_not_an_empty_one(tmp_path, content):
    """Without a marker every ad looks new -- the flood the marker prevents."""
    path = tmp_path / "s.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(StateError, match="no 'last_check'"):
        load_last_check(str(path))


def test_unreadable_timestamp_is_an_error(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text('last_check: "yesterday"\n', encoding="utf-8")
    with pytest.raises(StateError, match="not a"):
        load_last_check(str(path))


def test_quoted_and_unquoted_yaml_timestamps_both_work(tmp_path):
    """PyYAML turns an unquoted timestamp into a datetime by itself."""
    quoted = tmp_path / "q.yaml"
    quoted.write_text('last_check: "2026-08-30 21:38:26"\n', encoding="utf-8")
    bare = tmp_path / "b.yaml"
    bare.write_text("last_check: 2026-08-30 21:38:26\n", encoding="utf-8")
    assert load_last_check(str(quoted)) == load_last_check(str(bare)) == WHEN


def test_json_state_file(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"last_check": "2026-08-30 21:38:26"}), encoding="utf-8")
    assert load_last_check(str(path)) == WHEN


# --------------------------------------------------------------------------
# Writing it
# --------------------------------------------------------------------------


def test_roundtrip(tmp_path):
    path = str(tmp_path / "s.yaml")
    save_last_check(path, WHEN)
    assert load_last_check(path) == WHEN


def test_written_file_carries_only_the_marker(tmp_path):
    """It is rewritten every run, so nothing hand-edited may live in it."""
    path = tmp_path / "s.yaml"
    save_last_check(str(path), WHEN)
    body = [ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
    assert body == ['last_check: "2026-08-30 21:38:26"']


def test_directories_are_created(tmp_path):
    path = str(tmp_path / "deep" / "nested" / "s.yaml")
    save_last_check(path, WHEN)
    assert load_last_check(path) == WHEN


# --------------------------------------------------------------------------
# The cutoff itself
# --------------------------------------------------------------------------


def test_older_ads_are_dropped_and_newer_kept():
    ads = [ad("2026-08-30 23:00:00"), ad("2026-08-30 20:00:00")]
    kept, dropped = drop_older_than(ads, WHEN)
    assert [a["date"] for a in kept] == ["2026-08-30 23:00:00"]
    assert [a["date"] for a in dropped] == ["2026-08-30 20:00:00"]


def test_an_ad_exactly_at_the_cutoff_is_dropped():
    """The marker is the newest ad the last run saw, so an ad at the marker has
    already been handled; keeping it would re-present it on every run."""
    kept, dropped = drop_older_than([ad("2026-08-30 21:38:26")], WHEN)
    assert kept == [] and len(dropped) == 1


@pytest.mark.parametrize("date", ["", None, "not-a-date", "30/08/2026"])
def test_an_undatable_ad_is_kept(date):
    """Same one-sided bias as the accessory filter: when unsure, show it."""
    kept, dropped = drop_older_than([ad(date)], WHEN)
    assert len(kept) == 1 and dropped == []


def test_everything_is_partitioned():
    ads = [ad("2026-08-30 23:00:00"), ad("2026-08-30 01:00:00"), ad(None)]
    kept, dropped = drop_older_than(ads, WHEN)
    assert len(kept) + len(dropped) == len(ads)


# --------------------------------------------------------------------------
# The high-water mark
# --------------------------------------------------------------------------


def test_newest_date_is_the_maximum_not_the_first():
    ads = [ad("2026-08-30 10:00:00"), ad("2026-08-30 23:00:00"), ad("2026-08-30 12:00:00")]
    assert newest_date(ads) == datetime(2026, 8, 30, 23, 0, 0)


def test_newest_date_ignores_undatable_ads():
    assert newest_date([ad(None), ad("2026-08-30 10:00:00")]) == datetime(2026, 8, 30, 10, 0, 0)


@pytest.mark.parametrize("ads", [[], [ad(None)], [ad("nonsense")]])
def test_newest_date_is_none_when_nothing_is_datable(ads):
    """The caller must then leave the marker alone rather than advancing it
    past ads it never actually saw."""
    assert newest_date(ads) is None


def test_ad_date_parses_the_subito_format():
    assert ad_date(ad("2026-08-30 21:38:26")) == WHEN
    assert ad_date(ad("2026-08-30T21:38:26")) is None  # ISO T is not what subito sends


# --------------------------------------------------------------------------
# The cycle the orchestrator runs
# --------------------------------------------------------------------------


def test_marker_advances_and_the_same_ads_do_not_come_back(tmp_path):
    path = str(tmp_path / "s.yaml")
    first = [ad("2026-08-30 10:00:00", id="a"), ad("2026-08-30 12:00:00", id="b")]

    save_last_check(path, newest_date(first))
    kept, _ = drop_older_than(first, load_last_check(path))
    assert kept == [], "a re-run over the same ads yields nothing"

    later = [ad("2026-08-30 15:00:00", id="c")] + first
    kept, dropped = drop_older_than(later, load_last_check(path))
    assert [a["id"] for a in kept] == ["c"]
    assert [a["id"] for a in dropped] == ["a", "b"]
