"""Tests for the Telegram notifier.

Nothing here touches the network: `send_ad` is replaced where a test needs to
observe what would have been sent.
"""

import json
from datetime import datetime

import pytest
import telegram
from telegram import (
    TelegramError,
    credentials,
    format_message,
    load_seen,
    new_ads,
    notify,
    prune_seen,
    save_seen,
)


def ad(**over):
    base = {
        "id": "1",
        "title": "iPhone 17 256GB",
        "date": "2026-08-30 21:38:26",
        "price": 770.0,
        "currency": "EUR",
        "location": "Faenza (Ravenna)",
        "is_company": False,
        "category": "Telefonia",
        "link": "https://www.subito.it/telefonia/x-1.htm",
    }
    base.update(over)
    return base


@pytest.fixture
def sent(monkeypatch):
    """Collect what would be sent instead of calling Telegram."""
    calls = []
    monkeypatch.setattr(telegram, "send_ad", lambda a, t, c: calls.append(a))
    monkeypatch.setattr(telegram, "SEND_DELAY", 0)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:FAKE")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    return calls


# --------------------------------------------------------------------------
# Message formatting
# --------------------------------------------------------------------------


def test_message_has_the_fields_that_drive_a_decision():
    text = format_message(ad())
    for expected in ["iPhone 17 256GB", "770 EUR", "Telefonia", "Faenza (Ravenna)", "privato"]:
        assert expected in text


def test_html_is_escaped():
    """Ad titles really do contain & and <; unescaped they break the message."""
    text = format_message(ad(title="Cover <b>iPhone</b> & Co."))
    assert "&lt;b&gt;" in text and "&amp;" in text
    # The formatting the notifier itself adds must survive.
    assert "<b>Cover &lt;b&gt;iPhone&lt;/b&gt; &amp; Co.</b>" in text


def test_company_and_private_are_distinguished():
    assert "negozio" in format_message(ad(is_company=True))
    assert "privato" in format_message(ad(is_company=False))


def test_missing_price_does_not_crash():
    assert "n/a" in format_message(ad(price=None, currency=""))


def test_missing_optional_fields_are_omitted_not_blank():
    text = format_message(ad(category=None, location=None))
    assert "\U0001f3f7" not in text and "\U0001f4cd" not in text


# --------------------------------------------------------------------------
# What counts as new
# --------------------------------------------------------------------------


def test_new_ads_skips_seen_ids():
    ads = [ad(id="1"), ad(id="2"), ad(id="3")]
    assert [a["id"] for a in new_ads(ads, {"2"})] == ["3", "1"]


def test_new_ads_sends_oldest_first():
    """Ads arrive newest-first; reversing means the newest lands last, on top."""
    ads = [ad(id="new"), ad(id="mid"), ad(id="old")]
    assert [a["id"] for a in new_ads(ads, set())] == ["old", "mid", "new"]


def test_seen_ids_survive_a_roundtrip(tmp_path):
    path = str(tmp_path / "seen.json")
    save_seen(path, {"b": "2026-08-30 12:00:00", "a": "2026-08-30 10:00:00"})
    assert load_seen(path) == {"a": "2026-08-30 10:00:00", "b": "2026-08-30 12:00:00"}
    # An id maps to its ad's date so prune_seen can tell which are still needed.
    assert json.loads(open(path, encoding="utf-8").read()) == {
        "a": "2026-08-30 10:00:00", "b": "2026-08-30 12:00:00"
    }
    assert list(json.loads(open(path, encoding="utf-8").read())) == ["a", "b"]  # sorted, diffable


def test_missing_seen_file_is_a_first_run_not_an_error(tmp_path):
    assert load_seen(str(tmp_path / "nope.json")) == {}


def test_corrupt_seen_file_is_an_error(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(TelegramError, match="not readable JSON"):
        load_seen(str(path))


# --------------------------------------------------------------------------
# Pruning -- what stops the seen-file growing without limit
# --------------------------------------------------------------------------

MARKER = datetime(2026, 8, 30, 12, 0, 0)


def test_pruning_drops_the_ids_the_cutoff_now_covers(tmp_path):
    """An id is worth keeping only while its ad could still reach the notifier.
    Once the marker is past it, the cutoff drops the ad first."""
    path = str(tmp_path / "seen.json")
    save_seen(path, {"old": "2026-08-30 09:00:00", "new": "2026-08-30 15:00:00"})

    kept, dropped = prune_seen(path, MARKER)

    assert (kept, dropped) == (1, 1)
    assert set(load_seen(path)) == {"new"}


def test_an_ad_at_the_marker_is_pruned(tmp_path):
    """Same boundary as the cutoff: at the marker means already handled."""
    path = str(tmp_path / "seen.json")
    save_seen(path, {"boundary": "2026-08-30 12:00:00"})

    assert prune_seen(path, MARKER) == (0, 1)
    assert load_seen(path) == {}


def test_a_clean_run_leaves_nothing_to_keep(tmp_path):
    """The point of the policy: the marker is the newest ad seen, so after a run
    that advances it no announced ad can still pass the cutoff."""
    ads = {"a": "2026-08-30 10:00:00", "b": "2026-08-30 11:00:00",
           "c": "2026-08-30 12:00:00"}
    path = str(tmp_path / "seen.json")
    save_seen(path, ads)

    newest = datetime(2026, 8, 30, 12, 0, 0)  # what save_last_check would record
    assert prune_seen(path, newest) == (0, 3)
    assert load_seen(path) == {}


def test_an_undatable_ad_is_never_pruned(tmp_path):
    """It passes the cutoff on every run, so its id is the only thing stopping
    it being announced again."""
    path = str(tmp_path / "seen.json")
    save_seen(path, {"nodate": "", "old": "2026-08-30 09:00:00"})

    assert prune_seen(path, MARKER) == (1, 1)
    assert set(load_seen(path)) == {"nodate"}


def test_pruning_a_missing_file_is_not_an_error(tmp_path):
    assert prune_seen(str(tmp_path / "nope.json"), MARKER) == (0, 0)


def test_the_file_is_left_alone_when_nothing_is_prunable(tmp_path):
    path = tmp_path / "seen.json"
    save_seen(str(path), {"new": "2026-08-30 15:00:00"})
    before = path.stat().st_mtime_ns

    assert prune_seen(str(path), MARKER) == (1, 0)
    assert path.stat().st_mtime_ns == before, "no rewrite when there is nothing to drop"


def test_a_legacy_list_file_is_read_and_then_cleared(tmp_path):
    """Files written before the format carried dates are bare lists. The scheme
    that wrote them advanced the marker every run, so those ads are all behind
    it -- they still suppress a duplicate on the run that reads them, then go."""
    path = tmp_path / "seen.json"
    path.write_text(json.dumps(["653223217", "659009160"]), encoding="utf-8")

    assert set(load_seen(str(path))) == {"653223217", "659009160"}
    assert new_ads([ad(id="659009160")], load_seen(str(path))) == []

    assert prune_seen(str(path), MARKER) == (0, 2)
    assert load_seen(str(path)) == {}


# --------------------------------------------------------------------------
# Sending
# --------------------------------------------------------------------------


def test_first_run_seeds_and_sends_nothing(tmp_path, sent):
    path = str(tmp_path / "seen.json")
    count, held = notify([ad(id="1"), ad(id="2")], path, seed=True)
    assert (count, held, sent) == (0, 0, [])
    assert set(load_seen(path)) == {"1", "2"}


def test_only_new_ads_are_sent(tmp_path, sent):
    path = str(tmp_path / "seen.json")
    notify([ad(id="1")], path, seed=True)
    notify([ad(id="2"), ad(id="1")], path)
    assert [a["id"] for a in sent] == ["2"]


def test_rerunning_does_not_resend(tmp_path, sent):
    path = str(tmp_path / "seen.json")
    ads = [ad(id="1")]
    notify(ads, path)
    notify(ads, path)
    notify(ads, path)
    assert len(sent) == 1


def test_limit_holds_back_the_oldest(tmp_path, sent):
    path = str(tmp_path / "seen.json")
    ads = [ad(id=str(i)) for i in range(10)]  # newest first
    count, held = notify(ads, path, limit=3)
    assert (count, held) == (3, 7)
    # Oldest-first ordering means the limit keeps the three newest.
    assert [a["id"] for a in sent] == ["2", "1", "0"]


def test_held_back_ads_are_not_resent_later(tmp_path, sent):
    """Everything present is recorded, so a truncated run does not leave a
    backlog that floods the next one."""
    path = str(tmp_path / "seen.json")
    ads = [ad(id=str(i)) for i in range(10)]
    notify(ads, path, limit=3)
    sent.clear()
    notify(ads, path)
    assert sent == []


def test_dry_run_sends_nothing_and_records_nothing(tmp_path, sent, capsys):
    path = str(tmp_path / "seen.json")
    count, _ = notify([ad(id="1")], path, dry_run=True)
    assert count == 1 and sent == []
    assert "would send" in capsys.readouterr().out
    assert load_seen(path) == {}, "a dry run must not mark ads as announced"


def test_a_failure_partway_keeps_what_was_already_delivered(tmp_path, monkeypatch):
    """The second send fails; the first must not be announced again."""
    path = str(tmp_path / "seen.json")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:FAKE")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(telegram, "SEND_DELAY", 0)

    delivered = []

    def flaky(a, token, chat_id):
        if len(delivered) == 1:
            raise TelegramError("Telegram refused the message (HTTP 429): Too Many Requests")
        delivered.append(a["id"])

    monkeypatch.setattr(telegram, "send_ad", flaky)
    with pytest.raises(TelegramError):
        notify([ad(id="2"), ad(id="1")], path)

    assert delivered == ["1"]
    assert set(load_seen(path)) == {"1"}


# --------------------------------------------------------------------------
# Credentials
# --------------------------------------------------------------------------


@pytest.mark.parametrize("present", [{}, {"TELEGRAM_BOT_TOKEN": "x"}, {"TELEGRAM_CHAT_ID": "y"}])
def test_missing_credentials_name_both_variables(monkeypatch, present):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    for key, value in present.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(TelegramError, match="TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID"):
        credentials()


def test_dry_run_needs_no_credentials(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    notify([ad(id="1")], str(tmp_path / "seen.json"), dry_run=True)
    assert "would send" in capsys.readouterr().out


# --------------------------------------------------------------------------
# The mock transport
# --------------------------------------------------------------------------


def read_jsonl(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def test_mock_needs_no_credentials(tmp_path, monkeypatch):
    """The whole point: exercise the pipeline before a bot exists."""
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    log = str(tmp_path / "n.jsonl")
    sent, _ = notify([ad(id="1")], str(tmp_path / "seen.json"), mock_path=log)
    assert sent == 1
    assert len(read_jsonl(log)) == 1


def test_mock_records_the_real_payload(tmp_path):
    log = str(tmp_path / "n.jsonl")
    notify([ad(id="1")], str(tmp_path / "seen.json"), mock_path=log)
    record = read_jsonl(log)[0]
    assert record["transport"] == "mock"
    payload = record["payload"]
    assert payload["parse_mode"] == "HTML"
    assert "iPhone 17 256GB" in payload["text"]
    assert payload["reply_markup"]["inline_keyboard"][0][0]["url"] == ad()["link"]


def test_mock_marks_ads_as_seen_unlike_a_dry_run(tmp_path):
    """This is the difference that makes it useful: state really advances."""
    seen = str(tmp_path / "seen.json")
    log = str(tmp_path / "n.jsonl")
    notify([ad(id="1")], seen, mock_path=log)
    assert set(load_seen(seen)) == {"1"}

    notify([ad(id="1")], seen, mock_path=log)
    assert len(read_jsonl(log)) == 1, "a second run must not re-announce"


def test_mock_appends_across_runs(tmp_path):
    seen = str(tmp_path / "seen.json")
    log = str(tmp_path / "n.jsonl")
    notify([ad(id="1")], seen, mock_path=log)
    notify([ad(id="2"), ad(id="1")], seen, mock_path=log)
    assert [r["payload"]["chat_id"] for r in read_jsonl(log)] == ["MOCK_CHAT_ID"] * 2


def test_mock_obeys_the_limit(tmp_path):
    log = str(tmp_path / "n.jsonl")
    ads = [ad(id=str(i)) for i in range(10)]
    sent, held = notify(ads, str(tmp_path / "seen.json"), limit=3, mock_path=log)
    assert (sent, held) == (3, 7)
    assert len(read_jsonl(log)) == 3


def test_mock_never_touches_the_network(tmp_path, monkeypatch):
    def explode(*a, **k):
        raise AssertionError("the mock must not make an HTTP request")

    monkeypatch.setattr(telegram.requests, "post", explode)
    notify([ad(id="1")], str(tmp_path / "seen.json"), mock_path=str(tmp_path / "n.jsonl"))


def test_mock_creates_its_directory(tmp_path):
    log = str(tmp_path / "deep" / "nested" / "n.jsonl")
    notify([ad(id="1")], str(tmp_path / "seen.json"), mock_path=log)
    assert len(read_jsonl(log)) == 1
