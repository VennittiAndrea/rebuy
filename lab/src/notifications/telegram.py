"""Send new ads to Telegram, one message each, with a button to the listing.

Only ads not seen before are sent. The ids already sent are kept in a small
JSON file, so re-running the pipeline does not re-announce the same listing --
without that, every run would repost everything and the notification would stop
being read.

Credentials come from the environment, never from a config file:

    export TELEGRAM_BOT_TOKEN=123456:ABC-DEF...
    export TELEGRAM_CHAT_ID=987654321

Usage:
    python3 telegram.py ads.json --seen seen.json
    python3 telegram.py ads.json --dry-run        # no credentials needed
"""

import argparse
import html
import json
import os
import sys
import time
from datetime import datetime

from curl_cffi import requests

API = "https://api.telegram.org/bot{token}/sendMessage"

# Telegram allows bursts but throttles sustained sending; a run announcing a
# dozen finds should not look like a flood.
SEND_DELAY = 0.5

# A safety valve: a widened config or a cleared seen-file could otherwise
# announce a hundred ads at once. Ads over the limit are marked as seen and
# skipped, not queued -- the newest are kept, and a backlog of stale finds
# arriving days later is worse than not being told at all.
DEFAULT_LIMIT = 20


class TelegramError(Exception):
    """Sending failed, or the credentials are not set."""


def credentials() -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise TelegramError(
            "set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID -- see lab/docs/NOTIFICATION.md"
        )
    return token, chat_id


def load_seen(path: str) -> set[str]:
    """Ids already announced. A missing file means this is the first run."""
    try:
        with open(path, encoding="utf-8") as handle:
            return set(json.load(handle))
    except FileNotFoundError:
        return set()
    except (ValueError, TypeError) as exc:
        raise TelegramError(f"{path}: not a readable list of ids ({exc})")


def save_seen(path: str, ids: set[str]) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(sorted(ids), indent=2) + "\n")


def format_message(ad: dict) -> str:
    """The listing as Telegram HTML. Every field is escaped: ad titles contain
    `&` and `<` often enough to break the message otherwise."""

    def esc(value):
        return html.escape(str(value)) if value else ""

    price = ad.get("price")
    price_line = f"{price:,.0f} {ad.get('currency') or ''}".strip() if price is not None else "n/a"
    seller = "negozio" if ad.get("is_company") else "privato"

    lines = [
        "\U0001f4e6 <b>New listing</b>",
        "",
        f"<b>{esc(ad.get('title'))}</b>",
        f"\U0001f4b0 {esc(price_line)}",
    ]
    if ad.get("category"):
        lines.append(f"\U0001f3f7 {esc(ad['category'])}")
    if ad.get("location"):
        lines.append(f"\U0001f4cd {esc(ad['location'])}")
    lines.append(f"\U0001f552 {esc(ad.get('date'))} · {seller}")
    return "\n".join(lines)


def build_payload(ad: dict, chat_id: str) -> dict:
    """Exactly what gets POSTed. The mock writes this, so what it records is
    the real thing rather than a rendering of it."""
    payload = {
        "chat_id": chat_id,
        "text": format_message(ad),
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }
    # The link goes in a button rather than the text: it keeps the message
    # short and gives a single obvious tap target.
    if ad.get("link"):
        payload["reply_markup"] = {
            "inline_keyboard": [[{"text": "\U0001f517 Open on subito", "url": ad["link"]}]]
        }
    return payload


def send_ad(ad: dict, token: str, chat_id: str) -> None:
    payload = build_payload(ad, chat_id)
    response = requests.post(API.format(token=token), json=payload, timeout=20)
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
    if not body.get("ok"):
        raise TelegramError(
            f"Telegram refused the message (HTTP {response.status_code}): "
            f"{body.get('description') or response.text[:200]}"
        )


def mock_sender(path: str):
    """A stand-in for Telegram that appends the payload to a JSONL file.

    Unlike a dry run this behaves like the real thing in every other respect --
    ids are recorded, the limit applies, the state advances -- so the rest of
    the pipeline can be exercised end to end before a bot exists.
    """
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    def send(ad: dict) -> None:
        record = {"sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                  "transport": "mock",
                  "payload": build_payload(ad, "MOCK_CHAT_ID")}
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"  mock  {(ad.get('price') or 0):7.0f}  {ad.get('title', '')[:52]}")

    return send


def telegram_sender():
    token, chat_id = credentials()
    # send_ad is looked up at call time, which keeps it monkeypatchable.
    return lambda ad: send_ad(ad, token, chat_id)


def new_ads(ads: list[dict], seen: set[str]) -> list[dict]:
    """Unseen ads, oldest first so the newest arrives last and sits on top."""
    fresh = [ad for ad in ads if str(ad.get("id")) not in seen]
    return list(reversed(fresh))


def notify(
    ads: list[dict],
    seen_path: str,
    dry_run: bool = False,
    limit: int = DEFAULT_LIMIT,
    seed: bool = False,
    mock_path: str | None = None,
) -> tuple[int, int]:
    """Send unseen ads. Returns (sent, held_back).

    `seed` records the ids without sending, which is what the first run should
    do: nobody wants their whole search history delivered as notifications.
    """
    seen = load_seen(seen_path)
    fresh = new_ads(ads, seen)

    if seed or not fresh:
        save_seen(seen_path, seen | {str(ad.get("id")) for ad in ads})
        return 0, 0

    held_back = max(0, len(fresh) - limit)
    batch = fresh[-limit:] if held_back else fresh

    if not dry_run:
        sender = mock_sender(mock_path) if mock_path else telegram_sender()

    for index, ad in enumerate(batch):
        if dry_run:
            print(f"  would send  {(ad.get('price') or 0):7.0f}  {ad.get('title', '')[:52]}")
            continue
        if index and not mock_path:  # the mock has nothing to rate-limit
            time.sleep(SEND_DELAY)
        sender(ad)
        # Recorded one at a time: if sending fails halfway, the ads already
        # delivered are not announced again on the next run.
        seen.add(str(ad.get("id")))
        save_seen(seen_path, seen)

    if dry_run:
        return len(batch), held_back

    save_seen(seen_path, seen | {str(ad.get("id")) for ad in ads})
    return len(batch), held_back


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ads", help="a JSON array of ads, e.g. a merged.json")
    parser.add_argument("--seen", default="seen.json", help="where the sent ids are remembered")
    parser.add_argument("--dry-run", action="store_true", help="print, do not send")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--seed", action="store_true", help="record ids without sending")
    parser.add_argument("--mock", metavar="PATH",
                        help="write payloads to PATH instead of Telegram; no bot needed")
    args = parser.parse_args()

    with open(args.ads, encoding="utf-8") as handle:
        ads = json.load(handle)
    print(f"read   {args.ads} · {len(ads)} ads")

    try:
        sent, held_back = notify(ads, args.seen, args.dry_run, args.limit, args.seed, args.mock)
    except TelegramError as exc:
        print(f"FAIL   {exc}", file=sys.stderr)
        return 1

    if args.seed:
        print(f"       seeded {len(ads)} ids, sent nothing -- only later arrivals notify")
    else:
        verb = "would send" if args.dry_run else ("mocked" if args.mock else "sent")
        print(f"       {verb} {sent} · {len(ads) - sent} already seen")
        if args.mock and sent:
            print(f"saved  {args.mock}")
    if held_back:
        print(f"WARN   {held_back} older ad(s) skipped by --limit {args.limit}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
