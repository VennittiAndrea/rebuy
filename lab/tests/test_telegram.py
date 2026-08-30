"""Tests for the Telegram notifier.

Nothing here touches the network: `send_ad` is replaced where a test needs to
observe what would have been sent.
"""

import json

import pytest
import telegram
from telegram import (
    TelegramError,
    credentials,
    format_message,
    load_seen,
    new_ads,
    notify,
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
    save_seen(path, {"b", "a"})
    assert load_seen(path) == {"a", "b"}
    assert json.loads(open(path, encoding="utf-8").read()) == ["a", "b"]  # sorted, diffable


def test_missing_seen_file_is_a_first_run_not_an_error(tmp_path):
    assert load_seen(str(tmp_path / "nope.json")) == set()


def test_corrupt_seen_file_is_an_error(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(TelegramError, match="not a readable list of ids"):
        load_seen(str(path))


# --------------------------------------------------------------------------
# Sending
# --------------------------------------------------------------------------


def test_first_run_seeds_and_sends_nothing(tmp_path, sent):
    path = str(tmp_path / "seen.json")
    count, held = notify([ad(id="1"), ad(id="2")], path, seed=True)
    assert (count, held, sent) == (0, 0, [])
    assert load_seen(path) == {"1", "2"}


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
    assert load_seen(path) == set(), "a dry run must not mark ads as announced"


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
    assert load_seen(path) == {"1"}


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
