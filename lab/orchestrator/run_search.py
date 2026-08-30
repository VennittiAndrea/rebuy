"""Run one configuration end to end: config -> URLs -> fetch -> parse -> merge.

Each search produces its own JSON, named after the site and category that
produced it, and the merge step combines them into merged.json.

    out/iphone-17/
        iphone-17-subito-telefonia.json
        iphone-17-subito-informatica.json
        iphone-17-merged.json

A search that fails does not stop the others: the run continues, says which
ones failed at the end, and exits non-zero.

Usage:
    python3 run_search.py [lab/config/search.yaml] [--out-dir out] [--delay 2.0]
"""

import argparse
import json
import os
import sys
import time
from dataclasses import asdict

# The lab has no package layout, so each step's directory goes on the path.
_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
for _step in ("search_parsing", "scraping", "json_parsing"):
    sys.path.insert(0, os.path.join(_SRC, _step))

from build_urls import ConfigError, Search, _slug, build_all, load_config  # noqa: E402
from fetch_html import check_page, fetch  # noqa: E402
from merge_ads import merge  # noqa: E402
from parse_ads import extract_ads  # noqa: E402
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

    merged, dropped = merge(ad_lists)
    merged_path = os.path.join(out_dir, f"{product}-merged.json")
    with open(merged_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(merged, ensure_ascii=False, indent=2) + "\n")

    print(f"merged {len(merged)} unique ads · {dropped} duplicate(s) dropped")
    if merged:
        print(f"       newest {merged[0].get('date')} · oldest {merged[-1].get('date')}")
    print(f"saved  {merged_path}")

    if failures:
        sys.stdout.flush()
        print(f"WARN   {len(failures)} search(es) failed: {', '.join(failures)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
