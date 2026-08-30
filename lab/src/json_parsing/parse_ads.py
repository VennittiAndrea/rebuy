"""Step 2: turn a subito.it search page into structured ad records.

The search page is Next.js and embeds its server state in a <script
id="__NEXT_DATA__"> blob, so the ads are already JSON -- there is no HTML to
parse and no need for BeautifulSoup.

Reads the page.html saved by fetch_html.py and writes a JSON array to ads.json.

Usage:
    python3 fetch_html.py
    python3 parse_ads.py [page.html] [-o ads.json] [--include-gallery]
"""

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass

# The blob is the whole server state; the ad lists live under items.
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)


@dataclass
class Ad:
    id: str
    title: str
    date: str
    price: float | None
    currency: str
    location: str
    is_company: bool
    n_images: int
    category: str
    link: str


def _price(features: dict) -> tuple[float | None, str]:
    """Return (amount, currency). Price is a dict keyed by uri, not a list."""
    values = features.get("/price", {}).get("values") or [{}]
    raw = values[0].get("key") or ""
    # Italian formatting: 1.200,50 -> 1200.50
    normalised = raw.replace(".", "").replace(",", ".")
    try:
        amount = float(normalised)
    except ValueError:
        return None, ""
    currency = "EUR" if "€" in (values[0].get("value") or "") else ""
    return amount, currency


def _location(geo: dict) -> str:
    """Town plus province, e.g. 'Pontecagnano Faiano (Salerno)'."""
    town = (geo.get("town") or {}).get("value") or ""
    province = (geo.get("city") or {}).get("value") or ""
    if town and province and town != province:
        return f"{town} ({province})"
    return town or province


def to_ad(raw: dict) -> Ad:
    amount, currency = _price(raw.get("features") or {})
    return Ad(
        # urn is 'id:ad:<uuid>:list:<id>'; the tail is the id used in the URL.
        id=raw["urn"].rsplit(":", 1)[-1],
        title=raw.get("subject") or "",
        date=raw.get("date") or "",
        price=amount,
        currency=currency,
        location=_location(raw.get("geo") or {}),
        # The seller name is empty for private sellers, so only the shop flag
        # is worth carrying.
        is_company=bool((raw.get("advertiser") or {}).get("company")),
        n_images=len(raw.get("images") or []),
        category=(raw.get("category") or {}).get("label") or "",
        link=(raw.get("urls") or {}).get("default") or "",
    )


def extract_ads(html: str, include_gallery: bool = False) -> list[Ad]:
    match = NEXT_DATA_RE.search(html)
    if not match:
        raise ValueError("no __NEXT_DATA__ blob found -- was the page fetched OK?")

    items = json.loads(match.group(1))["props"]["pageProps"]["initialState"]["items"]
    raw_ads = list(items.get("originalList") or [])
    if include_gallery:
        raw_ads += items.get("galleryList") or []

    ads, seen = [], set()
    for raw in raw_ads:
        ad = to_ad(raw)
        if ad.id not in seen:  # gallery overlaps originalList
            seen.add(ad.id)
            ads.append(ad)
    return ads


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("page", nargs="?", default="page.html")
    parser.add_argument("-o", "--out", default="ads.json")
    parser.add_argument("--include-gallery", action="store_true")
    args = parser.parse_args()

    try:
        with open(args.page, encoding="utf-8") as handle:
            html = handle.read()
    except FileNotFoundError:
        print(f"FAIL   {args.page} not found -- run fetch_html.py first", file=sys.stderr)
        return 1
    print(f"read   {args.page} · {len(html) / 1024:.0f} KB")

    try:
        ads = extract_ads(html, include_gallery=args.include_gallery)
    except (ValueError, KeyError) as exc:
        sys.stdout.flush()
        print(f"FAIL   {exc}", file=sys.stderr)
        return 1

    source = "originalList + galleryList" if args.include_gallery else "originalList"
    prices = [ad.price for ad in ads if ad.price is not None]
    summary = f"{len(ads)} ads ({source}) · {sum(ad.is_company for ad in ads)} shops"
    if prices:
        summary += f" · {min(prices):.0f}-{max(prices):.0f} EUR"
    print(f"       {summary}")

    payload = json.dumps([asdict(ad) for ad in ads], ensure_ascii=False, indent=2)
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(payload + "\n")

    print(f"saved  {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
