"""Drop ads older than the last run, and remember where this run got to.

The marker lives in its own small file, referenced from the search config by
`state_file`, so a run rewrites only that file and never touches the config you
hand-edit.

A missing marker is an error, not an empty one: without it the run would treat
every ad on the page as new, which is exactly the flood the marker exists to
prevent. `run_search.py --init-state` writes the first one.

Usage:
    python3 cutoff.py ads.json --state search.state.yaml
"""

import argparse
import json
import os
import sys
from datetime import datetime

# The format subito puts in `date`: "2026-08-30 22:35:21". Space, not ISO "T".
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

KEY = "last_check"


class StateError(Exception):
    """The state file is missing, unreadable, or has no usable marker."""


def _parse(value, where: str) -> datetime:
    # PyYAML turns an unquoted timestamp into a datetime by itself, so accept
    # both that and the quoted string this module writes.
    if isinstance(value, datetime):
        return value
    try:
        return datetime.strptime(str(value).strip(), DATE_FORMAT)
    except ValueError:
        raise StateError(f"{where}: '{value}' is not a {DATE_FORMAT} timestamp")


def load_last_check(path: str) -> datetime:
    try:
        with open(path, encoding="utf-8") as handle:
            if path.endswith((".yaml", ".yml")):
                import yaml

                raw = yaml.safe_load(handle)
            else:
                raw = json.load(handle)
    except FileNotFoundError:
        raise StateError(f"{path} not found -- run with --init-state to create it")

    if not isinstance(raw, dict) or raw.get(KEY) in (None, ""):
        raise StateError(f"{path}: no '{KEY}' -- run with --init-state to set it")
    return _parse(raw[KEY], path)


def save_last_check(path: str, when: datetime) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    stamp = when.strftime(DATE_FORMAT)
    with open(path, "w", encoding="utf-8") as handle:
        if path.endswith((".yaml", ".yml")):
            handle.write(
                "# Rewritten after every run. Ads older than this are dropped.\n"
                "# It is the newest ad seen, not the wall clock, so the marker\n"
                "# and the ads it is compared against share one clock.\n"
                f'{KEY}: "{stamp}"\n'
            )
        else:
            handle.write(json.dumps({KEY: stamp}, indent=2) + "\n")


def ad_date(ad: dict) -> datetime | None:
    try:
        return datetime.strptime((ad.get("date") or "").strip(), DATE_FORMAT)
    except ValueError:
        return None


def drop_older_than(ads: list[dict], cutoff: datetime) -> tuple[list[dict], list[dict]]:
    """Return (kept, dropped). Kept means strictly newer than the cutoff: the
    marker is the newest ad the previous run already saw, so keeping an ad at
    the marker would re-present that same ad on every run.

    An ad whose date cannot be read is kept -- that one still fails towards
    showing you the ad, because there is nothing to compare."""
    kept, dropped = [], []
    for ad in ads:
        when = ad_date(ad)
        (dropped if when is not None and when <= cutoff else kept).append(ad)
    return kept, dropped


def newest_date(ads: list[dict]) -> datetime | None:
    """The high-water mark to record, or None when nothing datable was found."""
    dates = [d for d in (ad_date(ad) for ad in ads) if d is not None]
    return max(dates) if dates else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ads", help="a JSON array of ads")
    parser.add_argument("--state", required=True)
    parser.add_argument("-o", "--out", help="write the kept ads here")
    parser.add_argument("--init-state", action="store_true", help="write the marker and stop")
    args = parser.parse_args()

    with open(args.ads, encoding="utf-8") as handle:
        ads = json.load(handle)

    if args.init_state:
        mark = newest_date(ads) or datetime.now()
        save_last_check(args.state, mark)
        print(f"init   {args.state} · {KEY} = {mark:{DATE_FORMAT}}")
        return 0

    try:
        cutoff = load_last_check(args.state)
    except StateError as exc:
        print(f"FAIL   {exc}", file=sys.stderr)
        return 1

    kept, dropped = drop_older_than(ads, cutoff)
    print(f"cutoff {len(kept)} newer than {cutoff:{DATE_FORMAT}} · {len(dropped)} older, dropped")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(kept, ensure_ascii=False, indent=2) + "\n")
        print(f"saved  {args.out}")

    mark = newest_date(ads)
    if mark:
        save_last_check(args.state, mark)
        print(f"       {KEY} -> {mark:{DATE_FORMAT}}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
