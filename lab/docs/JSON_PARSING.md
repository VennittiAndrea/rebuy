The ads do not need HTML parsing.

The subito.it search page is Next.js and embeds its server state in a
`<script id="__NEXT_DATA__" type="application/json">` blob. The ad list is
already structured JSON at:

```
props.pageProps.initialState.items.originalList
```

30 ads per page. No BeautifulSoup, no CSS selectors, nothing to break when the
markup changes. Alongside it, `galleryList` holds 12 promoted ads whose overlap
with `originalList` varies per fetch (1 and 6 observed), so `--include-gallery`
must dedupe by `id` -- it does. `items.total` / `items.totalPages` give the
result count for pagination later.

Record structure:
- id: string          -- dedupe key, also the number at the end of the link
- title: string
- date: string        -- "2026-08-29 14:34:34" (space, not ISO T)
- price: number|null
- currency: string    -- "EUR"
- location: string    -- "Pontecagnano Faiano (Salerno)" = town (province)
- is_company: bool    -- shop vs private seller
- n_images: number
- category: string    -- "Telefonia"
- link: url_string

`id` and `category` are not cosmetic: NOTIFICATION.md sends `Category` in the
message, and "New Listing Detected" needs a stable key to tell new from seen.

There is no seller name. `advertiser.name` in the payload is empty for private
sellers -- 0/30 on a live fetch, only shops ever fill it -- so the shop flag is
the only part worth carrying.

Two gotchas that cost time:
- `features` is a **dict keyed by uri**, not a list. Price is
  `ad["features"]["/price"]["values"][0]`, where `key` is the bare number
  (`"400"`) and `value` is display text (`"400 €"`). Italian thousands use
  `.` and decimals `,`.
- The blob is the *whole* server state, so it is large. Match the script tag,
  do not try to JSON-decode the page.

These are the individual steps, useful when iterating on the parser. To run a
whole configuration in one command, see ORCHESTRATOR.md; `merge_ads.py`, which
combines several of these JSONs into one, is documented there too.

Pipeline -- steps over files on disk. The URL comes from `build_urls.py`
(SEARCH_PARSING.md); `fetch_html.py` saves `page.html`, `parse_ads.py` reads it
and writes `ads.json`:

```
$ python3 lab/src/scraping/fetch_html.py
GET    https://www.subito.it/annunci-italia/vendita/usato/?q=iphone
       HTTP 200 · 386 KB · 1.68s · impersonate=chrome
       __NEXT_DATA__ present -- page has the ad data
saved  page.html

$ python3 lab/src/json_parsing/parse_ads.py
read   page.html · 386 KB
       30 ads (originalList) · 3 shops · 3-1100 EUR
saved  ads.json
```

Both report what happened rather than a byte count, because a byte count cannot
distinguish the search page from an error page. `fetch_html.py` validates the
response before saving it, and **exits 1 without touching `page.html`** when it
is not a results page -- see "Validating the response" in SEARCH_PARSING.md.
That makes `fetch && parse` stop at the right step with the right diagnosis,
and leaves the last good page intact.

Both defaults can be overridden (`fetch_html.py -o other.html`,
`parse_ads.py other.html -o other.json`). Keeping the page on disk is the point:
the origin is Akamai-protected and rate-sensitive, so iterating on the parser
should cost zero requests -- fetch once, re-run the parser as often as needed.

Extraction, in full:

```
import json, re

NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)

def extract(html):
    blob = NEXT_DATA_RE.search(html).group(1)
    items = json.loads(blob)["props"]["pageProps"]["initialState"]["items"]
    return items["originalList"]

for ad in extract(open("page.html", encoding="utf-8").read()):
    print(ad["subject"],
          ad["features"]["/price"]["values"][0]["key"],
          ad["geo"]["town"]["value"],
          len(ad["images"]),
          ad["urls"]["default"])
```
