"""Step 1: can we retrieve the HTML of a subito.it search page?

Saves the HTML to page.html, which parse_ads.py then reads. Keeping the page
on disk means a parser change costs no request against the origin.

Usage:
    python3 fetch_html.py [url] [-o page.html]
"""

import argparse
import json
import os
import re
import sys
import time

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException

DEFAULT_URL = "https://www.subito.it/annunci-italia/vendita/usato/?q=iphone"

# subito.it sits behind Akamai Bot Manager, which fingerprints the TLS
# ClientHello. Browser-looking headers are not enough -- plain `requests`
# gets 403 with the exact same headers that work from curl. curl_cffi
# impersonates Chrome's TLS handshake, which is what actually gets through.
IMPERSONATE = "chrome"

HEADERS = {"Accept-Language": "it-IT,it;q=0.9,en;q=0.8"}

# The Next.js state blob parse_ads.py needs; its presence is the real test of
# whether the fetch got the search page rather than a challenge.
NEXT_DATA_MARKER = "__NEXT_DATA__"
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)

# The headline on subito's "page does not exist" page. Checked as well as the
# status because it is the one marker present on both shapes of that page --
# the 13 KB static one and the 64 KB one that carries state.
WRONG_SEARCH_MARKER = "Su Subito trovi tutto"

# Set CURL_CA_BUNDLE when behind a TLS-intercepting proxy; otherwise certifi.
CA_BUNDLE = os.environ.get("CURL_CA_BUNDLE") or True


def fetch(url: str, timeout: int = 20):
    """Return the response. An error status is not raised: subito's own error
    page carries the reason, and check_page() reads it."""
    return requests.get(
        url,
        headers=HEADERS,
        impersonate=IMPERSONATE,
        timeout=timeout,
        verify=CA_BUNDLE,
    )


def _page_state(html: str) -> dict:
    """subito's embedded state, or {} when the page carries none."""
    match = NEXT_DATA_RE.search(html)
    if not match:
        return {}
    try:
        return json.loads(match.group(1))
    except ValueError:
        return {}


def check_page(html: str, status: int) -> str | None:
    """Return why this is not a search results page, or None when it is.

    A bad URL segment gets subito's "Su Subito trovi tutto. Questa pagina,
    pero, non c'e..." page, in one of two shapes, and all three signals are
    checked because no single one covers both:

    - the headline text, the only marker present on both shapes, and the only
      one that would still catch the page if it came back with a 200;
    - `pageProps.statusCode`, 404 on the shape that carries state (that page
      ships a full __NEXT_DATA__ blob, so the marker check alone accepts it);
    - the HTTP status.

    The stateful shape also carries `query`, subito's own split of the path,
    which names the offending segment.
    """
    state = _page_state(html)
    page_status = state.get("props", {}).get("pageProps", {}).get("statusCode")

    if WRONG_SEARCH_MARKER in html or page_status == 404 or status == 404:
        segments = state.get("query") or {}
        detail = ""
        if segments:
            shown = ", ".join(f"{k}={v}" for k, v in segments.items())
            detail = f"\n       subito read the URL as: {shown}"
        return f"no such page on subito (HTTP {status}) -- a path segment is wrong.{detail}"

    if status != 200 or (page_status is not None and page_status != 200):
        return f"unexpected status (HTTP {status}, page says {page_status})"

    if NEXT_DATA_MARKER not in html:
        return (
            f"no {NEXT_DATA_MARKER} in the response -- looks like a bot\n"
            f"       challenge, not the search page."
        )
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default=DEFAULT_URL)
    parser.add_argument("-o", "--out", default="page.html")
    args = parser.parse_args()

    print(f"GET    {args.url}")
    started = time.monotonic()
    try:
        response = fetch(args.url)
    except RequestException as exc:
        sys.stdout.flush()  # keep the report in order when it is redirected
        print(f"FAIL   {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    elapsed = time.monotonic() - started

    html = response.text
    print(
        f"       HTTP {response.status_code} · {len(html) / 1024:.0f} KB · "
        f"{elapsed:.2f}s · impersonate={IMPERSONATE}"
    )

    # A 200 is not proof of success, and neither is the presence of the data
    # blob: the "page does not exist" page ships one too.
    problem = check_page(html, response.status_code)
    if problem:
        # Nothing is written: an error page is not worth keeping, and it must
        # not replace the last good page.html that parse_ads.py reads.
        sys.stdout.flush()
        print(f"FAIL   {problem}", file=sys.stderr)
        return 1

    print(f"       {NEXT_DATA_MARKER} present -- page has the ad data")
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(html)
    print(f"saved  {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
