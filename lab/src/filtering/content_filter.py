"""Keep only ads whose page text contains the configured keywords.

The search page gives a title and nothing else, so words a seller writes in the
body -- "garanzia", "fattura", "sigillato" -- are invisible until the ad's own
page is fetched. This step fetches it, one request per ad, and matches the
keywords against the title plus that text.

It is opt-in for that reason: it costs a request per ad, so it runs after the
cutoff, when only genuinely new ads are left.

Usage:
    python3 content_filter.py ads.json --keywords garanzia perfetto [--match-all]
"""

import argparse
import html as htmllib
import json
import re
import sys
import time

from filter_ads import _alternation

# The body text, as subito publishes it for link previews. A meta tag is a far
# steadier target than a CSS-module class name, and it carries the whole
# description -- 464 chars on the ad this was checked against.
OG_DESCRIPTION_RE = re.compile(
    r'<meta property="og:description" content="(.*?)"\s*/?>', re.S
)


def extract_text(page: str) -> str:
    """The ad's own words, or "" when the page carries none."""
    match = OG_DESCRIPTION_RE.search(page)
    return htmllib.unescape(match.group(1)) if match else ""


def keyword_pattern(keyword: str) -> re.Pattern:
    """Word-boundary match, tolerant of Italian endings.

    Reuses the accessory filter's rule, so "perfetto" also finds "perfetta"
    and "perfette". Matching more here keeps more ads, which is the safe
    direction for a filter that decides what you never get told about.
    """
    return re.compile(rf"\b{_alternation([keyword])}\b", re.IGNORECASE)


def matches(text: str, patterns: list[re.Pattern], match_all: bool) -> bool:
    """One keyword is enough, unless `match_all` demands every one of them."""
    test = all if match_all else any
    return test(pattern.search(text) for pattern in patterns)


def filter_by_content(ads, keywords, match_all=False, fetch_text=None, delay=0.0, log=print):
    """Return (kept, dropped, unreadable).

    `unreadable` are ads whose page could not be read; they are **kept**, and
    counted separately so the report can say so. An ad that cannot be checked
    is not evidence against the ad.
    """
    patterns = [keyword_pattern(k) for k in keywords if str(k).strip()]
    if not patterns:
        return list(ads), [], []

    kept, dropped, unreadable = [], [], []
    for index, ad in enumerate(ads):
        if index and delay:
            time.sleep(delay)

        text = None
        if ad.get("link"):
            try:
                text = fetch_text(ad["link"])
            except Exception as exc:  # any transport failure, named in the log
                log(f"  warn  {type(exc).__name__} on {ad.get('title', '')[:40]}")

        if text is None:
            unreadable.append(ad)
            kept.append(ad)
            continue

        # The title is searched too: it is free, and sellers often put the
        # decisive word there rather than in the body.
        haystack = f"{ad.get('title') or ''}\n{text}"
        if matches(haystack, patterns, match_all):
            kept.append(ad)
        else:
            dropped.append(ad)
    return kept, dropped, unreadable


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ads", help="a JSON array of ads")
    parser.add_argument("--keywords", nargs="+", required=True)
    parser.add_argument("--match-all", action="store_true",
                        help="require every keyword; the default is any one of them")
    parser.add_argument("-o", "--out", default="content.json")
    parser.add_argument("--delay", type=float, default=1.0)
    args = parser.parse_args()

    sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/scraping")
    from fetch_html import fetch

    def fetch_text(link):
        response = fetch(link)
        return extract_text(response.text) if response.status_code == 200 else None

    with open(args.ads, encoding="utf-8") as handle:
        ads = json.load(handle)
    print(f"read   {args.ads} · {len(ads)} ads")

    kept, dropped, unreadable = filter_by_content(
        ads, args.keywords, args.match_all, fetch_text, args.delay
    )
    print(f"content {len(kept)} matched {'all' if args.match_all else 'any'} of "
          f"{', '.join(args.keywords)} · {len(dropped)} dropped")
    if unreadable:
        print(f"WARN   {len(unreadable)} page(s) unreadable, ads kept", file=sys.stderr)

    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(kept, ensure_ascii=False, indent=2) + "\n")
    print(f"saved  {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
