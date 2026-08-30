"""Step 1: can we retrieve the HTML of a subito.it search page?

Saves the HTML to page.html, which parse_ads.py then reads. Keeping the page
on disk means a parser change costs no request against the origin.

Usage:
    python3 fetch_html.py [url] [-o page.html]
"""

import argparse
import os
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

# Set CURL_CA_BUNDLE when behind a TLS-intercepting proxy; otherwise certifi.
CA_BUNDLE = os.environ.get("CURL_CA_BUNDLE") or True


def fetch(url: str, timeout: int = 20):
    """Return the response, so the caller can report on it."""
    response = requests.get(
        url,
        headers=HEADERS,
        impersonate=IMPERSONATE,
        timeout=timeout,
        verify=CA_BUNDLE,
    )
    response.raise_for_status()
    return response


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

    # A 200 is not proof of success: Akamai serves its bot challenge with one
    # too. The embedded server state is what makes the page worth parsing.
    has_data = NEXT_DATA_MARKER in html
    if has_data:
        print(f"       {NEXT_DATA_MARKER} present -- page has the ad data")

    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(html)
    print(f"saved  {args.out}")

    if not has_data:
        sys.stdout.flush()
        print(
            f"WARN   no {NEXT_DATA_MARKER} in the response -- looks like a bot\n"
            f"       challenge, not the search page. Saved anyway; inspect it.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
