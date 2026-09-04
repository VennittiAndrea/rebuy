The search page gives a title and nothing else.

Words a seller writes in the body -- `garanzia`, `fattura`, `sigillato`,
`perfetto` -- are invisible until the ad's own page is fetched. This step
fetches it and keeps only the ads whose text contains the keywords.

`lab/src/filtering/content_filter.py`, wired into the orchestrator between the
accessory filter and the notification.

## Turning it on

```yaml
keywords:
  - garanzia
  - perfetto
filter_content: true
content_match_all: false   # false -> at least one keyword; true -> every one
```

`filter_content` is the switch, not the presence of `keywords`. A config
written before this step existed keeps working and spends no extra requests;
the run warns that its keywords are being ignored.

`content_match_all` counts across title and body together. It is a plain
boolean, so there is no spelling to get wrong, and it is checked when the config
is read rather than when the filter runs -- a bad value must not cost a run of
fetching before anyone notices. `content_match_all: 1` is rejected too, since
Python would otherwise read it as true.

The config is the only place it is set; the orchestrator has no flag for it.
Same ad, same keywords, both settings:

```
content fetching 1 ad page(s) for any of: garanzia, perfetto
content 1 kept · 0 without the keyword(s)

content fetching 1 ad page(s) for all of: garanzia, perfetto
content 0 kept · 1 without the keyword(s)
```

## It costs a request per ad

That is why it is opt-in, and why it runs **last**. By the time it starts, the
cutoff has removed everything already handled and the accessory filter has
removed the covers, so it sees only genuinely new candidates -- typically a
handful, not thirty. It obeys the same `--delay` as the search fetches.

```
merged 35 unique ads · 0 duplicate(s) dropped
cutoff 30 newer than 2026-08-31 12:00:00 · 5 older, dropped
filter 3 look like accessories, not the product
content fetching 27 ad page(s) for any of: garanzia, perfetto
content 16 kept · 11 without the keyword(s)
saved  out/iphone-17/iphone-17-content.json · 16 ads
notify mocked 16 new ad(s)
state  last_check -> 2026-09-02 07:19:03
```

`<product>-content.json` is the new file, and it is what the notifier reads.
`merged.json` still holds the pre-content set, so the ads this step removed are
exactly the difference between the two.

## Where the text comes from

`<meta property="og:description">` -- the description subito publishes for link
previews. It carries the whole body, and a meta tag is a far steadier target
than a CSS-module class name whose hash changes on every deploy. Detail pages
have **no** `__NEXT_DATA__` blob, unlike the search pages, so the approach used
in JSON_PARSING.md does not apply here.

The title is searched too. It is free, and sellers often put the decisive word
there rather than in the body.

Matching reuses the accessory filter's ending rule, so `perfetto` also finds
`perfetta` and `perfette`. Matching is case-insensitive and respects word
boundaries: `garanzia` does not match `garanzialand`.

## An unreadable page keeps the ad

Same one-sided bias as the accessory filter and the cutoff. If the page 410s
(the listing sold between the search and the check), times out, or carries no
description, the ad is **kept** and counted separately:

```
WARN   2 ad page(s) unreadable -- kept, since a page that cannot be read is
       not evidence against the ad
```

One failure does not stop the rest of the batch.

## The marker still advances

**Even when the filter drops every single ad.** Those ads were fetched and
judged; they were simply not wanted. Holding `last_check` because nothing
matched would make the next run re-fetch and re-judge the same ads, for ever,
and the run after that too.

This is the one difference from the other reasons a run holds the marker -- a
refused send or a failed search, where the ads were never *seen*. CUTOFF.md has
the full table.

## Tests

`lab/tests/test_content_filter.py`, 19 tests, no network: extraction and
entity-unescaping, `any` vs `all`, endings and word boundaries, unreadable
pages, ads with no link, ordering, and the guarantee that an empty keyword list
fetches nothing.

`lab/tests/test_run_search.py` covers the wiring: that the marker advances when
everything is filtered out, that only matching ads reach the notifier, that
both settings of `content_match_all` are honoured, that a 410 keeps the ad,
and that keywords alone do not switch the filter on.
