"""Step 1: can we retrieve the HTML of a subito.it search page?

Usage:
    python3 fetch_html.py [url] [-o out.html]
"""

import argparse
import os
import sys

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException

DEFAULT_URL = "https://www.subito.it/annunci-italia/vendita/usato/?q=iphone"

# subito.it sits behind Akamai Bot Manager, which fingerprints the TLS
# ClientHello. Browser-looking headers are not enough -- plain `requests`
# gets 403 with the exact same headers that work from curl. curl_cffi
# impersonates Chrome's TLS handshake, which is what actually gets through.
IMPERSONATE = "chrome"

HEADERS = {"Accept-Language": "it-IT,it;q=0.9,en;q=0.8"}

# Set CURL_CA_BUNDLE when behind a TLS-intercepting proxy; otherwise certifi.
CA_BUNDLE = os.environ.get("CURL_CA_BUNDLE") or True


def fetch(url: str, timeout: int = 20) -> str:
    response = requests.get(
        url,
        headers=HEADERS,
        impersonate=IMPERSONATE,
        timeout=timeout,
        verify=CA_BUNDLE,
    )
    response.raise_for_status()
    return response.text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default=DEFAULT_URL)
    parser.add_argument("-o", "--out", default="page.html")
    args = parser.parse_args()

    try:
        html = fetch(args.url)
    except RequestException as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(html)

    print(f"OK: {len(html)} chars -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
