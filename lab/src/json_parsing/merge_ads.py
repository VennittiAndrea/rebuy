"""Combine the per-search ad JSONs of one configuration into a single file.

One search produces one JSON. A configuration usually produces several -- one
per website x category -- and the same ad turns up in more than one of them.
This merges them: an ad appearing in several searches is kept once, and the
result is ordered newest first.

Usage:
    python3 merge_ads.py out/iphone-17/ -o out/iphone-17/merged.json
    python3 merge_ads.py a.json b.json -o merged.json
"""

import argparse
import glob
import json
import os
import sys
from datetime import datetime

# The format subito puts in `date`: "2026-08-30 17:33:34". Space, not ISO "T".
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Sorts after every real date, so undated ads land at the end instead of the top.
UNDATED = datetime.min


def ad_date(ad: dict) -> datetime:
    try:
        return datetime.strptime(ad.get("date") or "", DATE_FORMAT)
    except ValueError:
        return UNDATED


def expand(paths: list[str]) -> list[str]:
    """Turn directories into the .json files inside them, leaving files alone."""
    found = []
    for path in paths:
        if os.path.isdir(path):
            found += sorted(glob.glob(os.path.join(path, "*.json")))
        else:
            found.append(path)
    # A previous merge output in the same directory would double every ad.
    # Matched by suffix because the orchestrator prefixes it with the product:
    # out/iphone-17/iphone-17-merged.json.
    return [p for p in found if not os.path.basename(p).endswith("merged.json")]


def load_ads(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        ads = json.load(handle)
    if not isinstance(ads, list):
        raise ValueError(f"{path}: expected a list of ads")
    return ads


def merge(ad_lists: list[list[dict]]) -> tuple[list[dict], int]:
    """Return (merged, duplicates_dropped), newest first, one ad per link.

    Sorting before de-duplicating is what makes the survivor the newest copy:
    the same ad refetched later can carry an edited price, and the fresher
    reading is the one worth keeping.
    """
    everything = [ad for ads in ad_lists for ad in ads]
    everything.sort(key=ad_date, reverse=True)

    merged, seen = [], set()
    for ad in everything:
        key = ad.get("link") or ad.get("id")
        if key in seen:
            continue
        seen.add(key)
        merged.append(ad)
    return merged, len(everything) - len(merged)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="JSON files, or a directory of them")
    parser.add_argument("-o", "--out", default="merged.json")
    args = parser.parse_args()

    paths = expand(args.paths)
    if not paths:
        print("FAIL   no .json files to merge", file=sys.stderr)
        return 1

    ad_lists = []
    for path in paths:
        try:
            ads = load_ads(path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"FAIL   {exc}", file=sys.stderr)
            return 1
        ad_lists.append(ads)
        print(f"read   {path} · {len(ads)} ads")

    merged, dropped = merge(ad_lists)

    summary = f"{len(merged)} unique ads · {dropped} duplicate(s) dropped"
    if merged:
        newest, oldest = merged[0].get("date"), merged[-1].get("date")
        summary += f" · {oldest} .. {newest}"
    print(f"       {summary}")

    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
    print(f"saved  {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
