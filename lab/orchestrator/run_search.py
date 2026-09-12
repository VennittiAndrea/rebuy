"""Run one configuration end to end: config -> URLs -> fetch -> parse -> merge.

Each search produces its own JSON, named after the site and category that
produced it, and the merge step combines them into merged.json.

    out/iphone-17/
        iphone-17-subito-telefonia.json
        iphone-17-subito-informatica.json
        iphone-17-merged.json

Two directories, and the difference matters: `--out-dir` holds what the run
produces for you to read, and is safe to delete -- the next run rebuilds it.
`--state-dir` holds what the run reads back from itself, the seen-file and the
`last_check` marker; deleting that changes the next run's behaviour.

A search that fails does not stop the others: the run continues, says which
ones failed at the end, and exits non-zero.

Usage:
    python3 run_search.py [lab/config/search.yaml] [--out-dir out]
                          [--state-dir lab/state] [--delay 2.0]
"""

import argparse
import json
import os
import sys
import time
from dataclasses import asdict

# The lab has no package layout, so each step's directory goes on the path.
_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
for _step in ("search_parsing", "scraping", "json_parsing", "filtering", "notifications"):
    sys.path.insert(0, os.path.join(_SRC, _step))

from build_urls import ConfigError, Search, _slug, build_all, load_config  # noqa: E402
from fetch_html import check_page, fetch  # noqa: E402
from cutoff import (  # noqa: E402
    StateError,
    drop_older_than,
    load_last_check,
    newest_date,
    save_last_check,
)
from content_filter import extract_text, filter_by_content  # noqa: E402
from filter_ads import AccessoryFilter, VocabularyError, load_vocabulary, split_ads  # noqa: E402
from merge_ads import merge  # noqa: E402
from parse_ads import extract_ads  # noqa: E402
from telegram import TelegramError, notify, prune_seen  # noqa: E402
from curl_cffi.requests.exceptions import RequestException  # noqa: E402


def run_search(search: Search) -> list[dict]:
    """Fetch and parse one search. Raises RuntimeError with the reason."""
    try:
        response = fetch(search.url)
    except RequestException as exc:
        raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc

    problem = check_page(response.text, response.status_code)
    if problem:
        raise RuntimeError(problem.splitlines()[0])
    return [asdict(ad) for ad in extract_ads(response.text)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", nargs="?", default="lab/config/search.yaml")
    parser.add_argument("--out-dir", default="out")
    parser.add_argument("--state-dir", default="lab/state",
                        help="where the run keeps the state it reads back:"
                             " the seen-file, and the last_check marker")
    parser.add_argument("--init-state", action="store_true",
                        help="write the last_check marker from this run and stop")
    parser.add_argument("--dry-run-notify", action="store_true",
                        help="print the notifications instead of sending them")
    parser.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="seconds between fetches; the origin is rate-sensitive",
    )
    args = parser.parse_args()

    try:
        config = load_config(args.config)
        searches, warnings = build_all(config)
    except FileNotFoundError:
        print(f"FAIL   {args.config} not found", file=sys.stderr)
        return 1
    except ConfigError as exc:
        print(f"FAIL   {args.config}: {exc}", file=sys.stderr)
        return 1

    # Checked before any fetching: a missing marker must not cost requests.
    cutoff = None
    if config["state_file"] and not args.init_state:
        try:
            cutoff = load_last_check(config["state_file"])
        except StateError as exc:
            print(f"FAIL   {exc}", file=sys.stderr)
            return 1

    # The product is in the directory name, and in every filename too, so a
    # JSON stays identifiable once it is copied out of its directory.
    product = _slug(config["name"])
    out_dir = os.path.join(args.out_dir, product)
    os.makedirs(out_dir, exist_ok=True)
    print(f"config {args.config}")
    print(f"       \"{config['name']}\" · {len(searches)} search(es) · -> {out_dir}/")
    for warning in warnings:
        print(f"WARN   {warning}")

    ad_lists, failures = [], []
    for index, search in enumerate(searches):
        if index:  # not before the first, only between
            time.sleep(args.delay)
        label = f"{search.site}-{search.category}"
        try:
            ads = run_search(search)
        except (RuntimeError, ValueError) as exc:
            failures.append(label)
            sys.stdout.flush()
            print(f"FAIL   {label}: {exc}", file=sys.stderr)
            continue

        path = os.path.join(out_dir, f"{product}-{label}.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(ads, ensure_ascii=False, indent=2) + "\n")
        ad_lists.append(ads)
        print(f"  ok   {label} · {len(ads)} ads -> {os.path.basename(path)}")

    if not ad_lists:
        print("FAIL   every search failed; nothing to merge", file=sys.stderr)
        return 1

    merged, duplicates = merge(ad_lists)
    print(f"merged {len(merged)} unique ads · {duplicates} duplicate(s) dropped")

    # Recency before accessories: no point judging a title we already handled.
    high_water = newest_date(merged)
    if cutoff is not None:
        merged, stale = drop_older_than(merged, cutoff)
        print(f"cutoff {len(merged)} newer than {cutoff:%Y-%m-%d %H:%M:%S}"
              f" · {len(stale)} older, dropped")

    # Accessories last: de-duplicating first means an ad is judged once.
    try:
        vocabulary = load_vocabulary(config["exclude_vocabulary"])
    except VocabularyError as exc:
        print(f"FAIL   {exc}", file=sys.stderr)
        return 1
    kept, excluded = split_ads(merged, AccessoryFilter(
        config["name"], config["filter_accessories"], vocabulary
    ))
    if excluded:
        print(f"filter {len(excluded)} look like accessories, not the product")
        for ad in excluded:
            print(f"  drop {(ad.get('price') or 0):7.0f}  {ad.get('title', '')[:56]}")

    merged_path = os.path.join(out_dir, f"{product}-merged.json")
    with open(merged_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(kept, ensure_ascii=False, indent=2) + "\n")
    if kept:
        print(f"       newest {kept[0].get('date')} · oldest {kept[-1].get('date')}")
    print(f"saved  {merged_path} · {len(kept)} ads")

    # Written even when empty: "nothing was excluded" is worth being able to
    # see, and this file is the only way to audit a wrongly dropped bargain.
    excluded_path = os.path.join(out_dir, f"{product}-excluded.json")
    with open(excluded_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(excluded, ensure_ascii=False, indent=2) + "\n")
    print(f"saved  {excluded_path} · {len(excluded)} ads")

    # --init-state exists to create the first marker, so it writes it and stops
    # here: notifying about a page nobody has seen yet is the flood the marker
    # is there to prevent.
    if args.init_state:
        if failures:
            sys.stdout.flush()
            print(f"FAIL   --init-state wrote nothing: {', '.join(failures)} failed -- a first"
                  f" marker set from half a run hides the missing half for good", file=sys.stderr)
            return 1
        if config["state_file"] and high_water:
            save_last_check(config["state_file"], high_water)
            print(f"state  last_check -> {high_water:%Y-%m-%d %H:%M:%S} in {config['state_file']}")
        else:
            reason = ("no 'state_file' in the config" if not config["state_file"]
                      else "no ad in this run had a readable date")
            sys.stdout.flush()
            print(f"WARN   --init-state wrote nothing: {reason}", file=sys.stderr)
        return 0

    # Content filtering last, and only here: it costs a request per ad, so it
    # must see the smallest set -- after the cutoff and after the accessories.
    if config["filter_content"] and config["keywords"] and kept:
        def fetch_text(link):
            response = fetch(link)
            # 410 means the ad is already gone; treat it as unreadable rather
            # than as evidence, and let the ad through to be judged by a human.
            return extract_text(response.text) if response.status_code == 200 else None

        print(f"content fetching {len(kept)} ad page(s) for"
              f" {'all' if config['content_match_all'] else 'any'} of:"
              f" {', '.join(config['keywords'])}")
        kept, unmatched, unreadable = filter_by_content(
            kept, config["keywords"], config["content_match_all"], fetch_text, args.delay
        )
        for ad in unmatched:
            print(f"  drop {(ad.get('price') or 0):7.0f}  {ad.get('title', '')[:56]}")
        print(f"content {len(kept)} kept · {len(unmatched)} without the keyword(s)")
        if unreadable:
            sys.stdout.flush()
            print(f"WARN   {len(unreadable)} ad page(s) unreadable -- kept, since a page that"
                  f" cannot be read is not evidence against the ad", file=sys.stderr)

        content_path = os.path.join(out_dir, f"{product}-content.json")
        with open(content_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(kept, ensure_ascii=False, indent=2) + "\n")
        print(f"saved  {content_path} · {len(kept)} ads")

    # Not in out/: every other file there is derived and disposable, but this one
    # is an input to the next run. Deleting it re-seeds silently (see first_run
    # below) or re-announces, so it belongs with the marker it is pruned
    # against, not with artifacts you are meant to be able to wipe.
    seen_path = os.path.join(args.state_dir, f"{product}-seen.json")
    if config["notify"]:
        # Seed silently the first time: nobody wants a whole search history
        # delivered as notifications.
        first_run = not os.path.exists(seen_path)
        # "mock" swaps the transport only: ids are still recorded and the limit
        # still applies, so the rest of the pipeline behaves exactly as it will
        # once a real bot exists.
        mock_path = (
            os.path.join(out_dir, f"{product}-notifications.jsonl")
            if config["notify"] == "mock"
            else None
        )
        try:
            sent, held_back = notify(
                kept, seen_path, dry_run=args.dry_run_notify,
                seed=first_run, mock_path=mock_path,
            )
        except TelegramError as exc:
            sys.stdout.flush()
            print(f"FAIL   telegram: {exc}", file=sys.stderr)
            return 1
        how = "would send" if args.dry_run_notify else ("mocked" if mock_path else "sent")
        if first_run:
            print(f"notify seeded {len(kept)} ids, sent nothing -- only later arrivals notify")
        else:
            print(f"notify {how} {sent} new ad(s)")
            if mock_path and sent:
                print(f"saved  {mock_path}")
        if held_back:
            sys.stdout.flush()
            print(f"WARN   {held_back} older ad(s) skipped, not queued -- see NOTIFICATION.md", file=sys.stderr)

    # Last, and the order is the point: the marker is what hides these ads from
    # the next run, so it may only advance once this run has taken responsibility
    # for them -- delivered, recorded as seen, or knowingly suppressed by the
    # limit. A refused send returns above with the marker untouched, so the
    # cutoff re-admits the ads next run and the seen-file keeps the delivered
    # ones quiet. A dry run records nothing, so it must not move it either, and
    # a failed search means the run never saw that search's ads at all.
    if config["state_file"] and high_water and not args.dry_run_notify and not failures:
        save_last_check(config["state_file"], high_water)
        print(f"state  last_check -> {high_water:%Y-%m-%d %H:%M:%S} in {config['state_file']}")
        # Only once the marker has actually moved: every id it now covers is
        # dead weight in the seen-file, which is what keeps that file from
        # growing for ever. Held marker, nothing pruned -- those ids are the
        # retry set.
        remaining, pruned = prune_seen(seen_path, high_water)
        if pruned:
            print(f"prune  {pruned} id(s) the cutoff now covers · "
                  f"{remaining} kept in {os.path.basename(seen_path)}")

    if failures:
        sys.stdout.flush()
        print(f"FAIL   {len(failures)} of {len(searches)} search(es) failed:"
              f" {', '.join(failures)} -- reason(s) above", file=sys.stderr)
        if config["state_file"]:
            print(f"       last_check held at {cutoff:%Y-%m-%d %H:%M:%S}; rerun when it works."
                  f" Advancing it would drop whatever the failed search(es) would have returned",
                  file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
