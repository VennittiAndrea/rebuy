"""Tests for the orchestrator's marker discipline.

One invariant, four ways of breaking it: `last_check` advances only on a run
that took responsibility for the ads it is about to make invisible. A run that
bails -- a refused send, a preview -- must leave the marker where it was, or the
ads it skipped past are dropped by the next run's cutoff and never announced.

No network: `run_search.run_search` is replaced with canned ads and
`run_search.notify` with a double, so only the orchestrator is under test.
"""

import os
import sys

import pytest
from cutoff import load_last_check, save_last_check

_ORCHESTRATOR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "orchestrator"
)
sys.path.insert(0, _ORCHESTRATOR)

import run_search  # noqa: E402
import telegram  # noqa: E402

from datetime import datetime  # noqa: E402

BEFORE = datetime(2026, 8, 30, 10, 0, 0)
NEWEST = datetime(2026, 8, 30, 12, 0, 0)

ADS = [
    {"id": "b", "title": "iPhone 17", "date": "2026-08-30 12:00:00", "price": 900.0},
    {"id": "a", "title": "iPhone 17", "date": "2026-08-30 11:00:00", "price": 800.0},
]


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A configured run with the marker already at BEFORE, so both ads are new.

    Returns the object the tests drive: `.run(*flags)` invokes main() and
    `.marker` reads back what the state file now says.
    """
    state = tmp_path / "s.yaml"
    config = tmp_path / "search.yaml"
    config.write_text(
        'name: iPhone 17\n'
        'notify: "mock"\n'
        "filter_accessories: false\n"
        "category: [telefonia, informatica]\n"
        f'state_file: "{state}"\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(run_search, "run_search", lambda search: list(ADS))

    class Lab:
        calls = []

        def seed_marker(self, when=BEFORE):
            save_last_check(str(state), when)

        def notify_with(self, fake):
            monkeypatch.setattr(run_search, "notify", fake)

        def fail_on(self, category):
            """One search 403s, the other returns ads -- a partial run."""
            def fake(search):
                if search.category == category:
                    raise RuntimeError("HTTPError: 403")
                return list(ADS)

            monkeypatch.setattr(run_search, "run_search", fake)

        def record_notified(self):
            """Capture the ads handed to notify, so a partial run can be shown
            to still announce what it did find."""
            def fake(ads, *args, **kwargs):
                self.calls.append(list(ads))
                return len(ads), 0

            monkeypatch.setattr(run_search, "notify", fake)

        def run(self, *flags):
            monkeypatch.setattr(
                sys, "argv",
                ["run_search.py", str(config), "--out-dir", str(tmp_path / "out"),
                 "--delay", "0", *flags],
            )
            return run_search.main()

        def real_notify(self):
            """Use the notifier itself, over the mock transport the config asks
            for -- needed whenever a test looks at the seen-file."""
            monkeypatch.setattr(run_search, "notify", telegram.notify)

        @property
        def marker(self):
            return load_last_check(str(state))

        @property
        def state_exists(self):
            return state.exists()

        @property
        def seen(self):
            path = tmp_path / "out" / "iphone-17" / "iphone-17-seen.json"
            return telegram.load_seen(str(path))

    lab = Lab()
    lab.calls = []
    lab.notify_with(lambda *a, **k: (len(ADS), 0))
    return lab


def test_marker_advances_when_the_notification_succeeds(lab):
    lab.seed_marker()
    assert lab.run() == 0
    assert lab.marker == NEWEST


def test_marker_is_left_alone_when_the_send_fails(lab):
    """The point of the whole change: a refused send must be retryable. If the
    marker advanced here, the unsent ads would be dropped by the next run's
    cutoff and nothing would ever announce them."""

    def refuses(*args, **kwargs):
        raise run_search.TelegramError("Telegram refused the message")

    lab.seed_marker()
    lab.notify_with(refuses)

    assert lab.run() == 1
    assert lab.marker == BEFORE, "the marker must not move past ads nobody was told about"


def test_a_dry_run_leaves_the_marker_alone(lab):
    """--dry-run-notify records nothing, so advancing the marker would make the
    ads it previewed invisible to the next run: previewed, then lost."""
    lab.seed_marker()
    assert lab.run("--dry-run-notify") == 0
    assert lab.marker == BEFORE


def test_init_state_writes_the_marker_and_notifies_nothing(lab):
    """--init-state exists to create the first marker; it must still stop before
    notifying, or turning the feature on would deliver the whole page."""

    def must_not_run(*args, **kwargs):
        raise AssertionError("--init-state must return before notifying")

    lab.notify_with(must_not_run)

    assert not lab.state_exists
    assert lab.run("--init-state") == 0
    assert lab.marker == NEWEST


def test_a_failed_search_holds_the_marker(lab):
    """A failed search is not a partial success. Its ads are missing from this
    run, and advancing the marker past them would hide them from the next one
    too -- the strict cutoff would drop them permanently."""
    lab.seed_marker()
    lab.fail_on("informatica")

    assert lab.run() == 1
    assert lab.marker == BEFORE


def test_a_failed_search_still_announces_what_was_found(lab):
    """Holding the marker does not mean throwing the run away: the ads that were
    fetched are still announced, and the seen-file stops the retry repeating
    them once the failed search works again."""
    lab.seed_marker()
    lab.fail_on("informatica")
    lab.record_notified()

    assert lab.run() == 1
    assert [ad["id"] for ad in lab.calls[0]] == ["b", "a"]


def test_init_state_refuses_to_write_from_a_partial_run(lab):
    """A first marker set from half a run hides the missing half for good."""
    lab.fail_on("informatica")

    assert lab.run("--init-state") == 1
    assert not lab.state_exists


def test_a_clean_run_leaves_the_seen_file_empty(lab):
    """The seen-file is a retry buffer, not a history. Once the marker has moved
    to the newest ad, the cutoff suppresses every announced ad by itself and
    there is nothing left worth remembering -- which is what bounds the file."""
    lab.seed_marker()
    lab.real_notify()

    assert lab.run() == 0
    assert lab.marker == NEWEST
    assert lab.seen == {}


def test_a_held_marker_keeps_the_seen_file(lab):
    """The mirror image: when the marker cannot move, the ids are the only thing
    stopping the retry re-announcing what already went out."""
    lab.seed_marker()
    lab.real_notify()
    lab.fail_on("informatica")

    assert lab.run() == 1
    assert lab.marker == BEFORE
    assert set(lab.seen) == {"a", "b"}


def test_marker_advances_when_notifications_are_off(tmp_path, monkeypatch, lab):
    """The save sits after the notify block, not inside it -- with `notify: false`
    there is nobody to take responsibility, and the marker must still advance."""
    config = tmp_path / "search.yaml"
    config.write_text(
        config.read_text(encoding="utf-8").replace('notify: "mock"', "notify: false"),
        encoding="utf-8",
    )
    lab.seed_marker()
    lab.notify_with(lambda *a, **k: (_ for _ in ()).throw(AssertionError("notify is off")))

    assert lab.run() == 0
    assert lab.marker == NEWEST
