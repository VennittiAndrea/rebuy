One config file describes a hunt; one command runs it end to end.

`lab/orchestrator/run_search.py` reads a search config, builds the URLs, fetches
and parses each search page, merges the results, drops what is old and what is
an accessory, optionally reads each surviving ad's own page, notifies you, and
records where it got to. Every one of those steps is a module under `lab/src/`
that also runs on its own, and each has its own document; this page is the map
between them.

| document | what it covers |
|---|---|
| `SEARCH_PARSING.md` | the config, the URL shape, and validating the response |
| `JSON_PARSING.md` | `__NEXT_DATA__`, the ad record, merging |
| `FILTERING.md` | the accessory filter and its vocabulary |
| `CUTOFF.md` | `last_check`, the recency window |
| `CONTENT_FILTER.md` | fetching each ad's page and matching keywords |
| `NOTIFICATION.md` | Telegram, the mock transport, the seen-file |
| `ORCHESTRATOR.md` | the chained run, per-search failure, output files |

## The map

```mermaid
flowchart TD
    cfg["lab/config/search.yaml"]
    vocab["lab/config/accessories.yaml"]
    state["lab/state/&lt;product&gt;.state.yaml<br/>last_check"]
    seen["lab/state/&lt;product&gt;-seen.json"]

    cfg --> build["search_parsing/build_urls.py<br/>build_all"]
    build -->|"one Search per site x category"| fetch["scraping/fetch_html.py<br/>fetch + check_page"]
    fetch -->|"HTML"| parse["json_parsing/parse_ads.py<br/>extract_ads"]
    parse -->|"one JSON per search"| merge["json_parsing/merge_ads.py<br/>merge"]
    merge -->|"unique, newest first"| cut["filtering/cutoff.py<br/>drop_older_than"]
    state -.->|"read before any fetch"| cut
    cut --> acc["filtering/filter_ads.py<br/>split_ads"]
    vocab -.-> acc
    acc -->|"kept"| content["filtering/content_filter.py<br/>filter_by_content"]
    acc -->|"excluded"| exc[("&lt;product&gt;-excluded.json")]
    content --> notify["notifications/telegram.py<br/>notify"]
    seen -.-> notify
    notify -->|"real"| tg(["Telegram API"])
    notify -->|"mock"| jsonl[("&lt;product&gt;-notifications.jsonl")]
    notify --> mark["cutoff.save_last_check<br/>+ telegram.prune_seen"]
    mark -.->|"rewritten"| state
    mark -.->|"pruned"| seen
```

Solid arrows are ads flowing through the run. Dotted arrows are the two state
files — the recency marker and the seen-file — which are read at the start and
rewritten at the end.

## The steps, in order

Each row is one stage of `main()` in `lab/orchestrator/run_search.py`, with the
module that does the work and the document that explains it.

| # | stage | code | `run_search.py` | doc |
|---|---|---|---|---|
| 0 | read and validate the config | `build_urls.load_config:90` | `:86` | `SEARCH_PARSING.md` |
| 1 | read `last_check` — before any request | `cutoff.load_last_check:42` | `:97-102` | `CUTOFF.md` |
| 2 | fan out to one URL per site x category | `build_urls.build_all:176` | `:87` | `SEARCH_PARSING.md` |
| 3 | fetch each page, `--delay` apart | `fetch_html.fetch:46` | `:115-125` | `SEARCH_PARSING.md` |
| 4 | reject error and challenge pages | `fetch_html.check_page:69` | `:60-62` | `SEARCH_PARSING.md` |
| 5 | pull the ads out of `__NEXT_DATA__` | `parse_ads.extract_ads:82` | `:63` | `JSON_PARSING.md` |
| 6 | merge, de-duplicate by link, newest first | `merge_ads.merge:56` | `:137` | `ORCHESTRATOR.md` |
| 7 | drop ads at or older than `last_check` | `cutoff.drop_older_than:83` | `:141-145` | `CUTOFF.md` |
| 8 | drop ads selling an accessory | `filter_ads.split_ads:175` | `:153-155` | `FILTERING.md` |
| 9 | fetch each ad's page, match keywords | `content_filter.filter_by_content:54` | `:196-220` | `CONTENT_FILTER.md` |
| 10 | send the ads never sent before | `telegram.notify:215` | `:240-243` | `NOTIFICATION.md` |
| 11 | advance `last_check`, prune the seen-file | `cutoff.save_last_check:59`, `telegram.prune_seen:101` | `:266-276` | `CUTOFF.md` |

## Why the order is the order

The sequence is not arbitrary; four of the joins are load-bearing.

**Cheap filters before expensive ones.** De-duplication costs nothing, the
recency cutoff costs nothing, the accessory filter is a few regex searches — the
content filter costs *one HTTP request per surviving ad*. So it runs last, on
the smallest set the run can produce (`run_search.py:194-196`).

**Merge before judging.** De-duplicating first means an ad found by two searches
is judged once, not twice (`run_search.py:147`).

**The marker moves last, and only on a clean run.** `last_check` is what hides
these ads from the next run, so it may only advance once this run has taken
responsibility for them — delivered, recorded as seen, or knowingly suppressed
by the limit. A refused send returns early with the marker untouched; a dry run
records nothing; a failed search means the run never saw that search's ads at
all. In each case the marker holds and the cutoff re-admits the ads next time
(`run_search.py:259-266`).

**Pruning follows the marker, never leads it.** An id earns its place in the
seen-file only while its ad could still reach the notifier. Once the marker has
moved past it, the cutoff drops that ad first and the id is dead weight — which
is what stops the file growing for ever (`telegram.prune_seen:101-124`).

```mermaid
flowchart TD
    kept["ads that survived filtering"] --> nq{"notify in the config?"}
    nq -->|"false"| mq
    nq -->|"true / mock"| fq{"seen-file exists?"}
    fq -->|"no, first run"| seed["seed: record every id, send nothing"]
    fq -->|"yes"| send["send the unseen ones, oldest first,<br/>newest 20 if there are more"]
    send --> rec["record each id as it is delivered"]
    seed --> mq
    rec --> mq{"any search failed,<br/>or --dry-run-notify?"}
    mq -->|"yes"| hold["hold last_check --<br/>the cutoff re-admits the ads next run"]
    mq -->|"no"| adv["last_check = newest ad this run saw"]
    adv --> prune["drop the seen ids the marker now covers"]
```

## The seen-file

`lab/state/<product>-seen.json` maps an id to the date of the ad it came from.
Four behaviours hang off it:

- **Dedupe.** `new_ads` drops any ad whose id is already in the file
  (`telegram.py:209-212`), so a scheduled run announces each listing exactly
  once.
- **The first run seeds silently.** `first_run` is keyed on the file simply not
  existing (`run_search.py:230`): the ids are recorded, nothing is sent, so
  turning notifications on does not deliver your whole search history.
- **Crash-safe.** An id is written as each individual send succeeds
  (`telegram.py:250-251`), so being rate-limited halfway through a batch resumes
  rather than repeats. A dry run records nothing (`telegram.py:253-254`).
- **It prunes itself.** Once a run has advanced `last_check`, `prune_seen` drops
  every id whose date is now behind the marker (`run_search.py:273`,
  `telegram.py:101-124`) — those ads cannot reach the notifier any more, because
  the cutoff drops them first.

So an empty `{}` is the file's normal resting state after a clean run, not a
sign that something was lost: it is a retry buffer for the ads still inside the
window, never a history of everything ever sent. It holds entries only when the
marker was held — a refused send, a failed search — and then it holds exactly
the ads awaiting the retry. `NOTIFICATION.md` has the rest of the lifecycle,
including the one entry that is never pruned.

## What a run writes

```
out/iphone-17/
    iphone-17-subito-telefonia.json      one search, one JSON
    iphone-17-subito-informatica.json
    iphone-17-merged.json                de-duplicated, cutoff, accessories removed
    iphone-17-excluded.json              what the accessory filter dropped
    iphone-17-content.json               what the content filter kept (opt-in)
    iphone-17-notifications.jsonl        the mock transport's messages
lab/state/
    iphone-17.state.yaml                 last_check, rewritten after a clean run
    iphone-17-seen.json                  id -> date, the ids already announced
```

**Two directories, and the difference is load-bearing.** `out/` is derived: every
file in it is rebuilt by the next run, so deleting it costs nothing but a fetch.
`lab/state/` is what the run reads back from *itself* — delete the seen-file and
the next run re-seeds silently and announces nothing; delete the marker and it
refuses to run at all. `rm -rf out/` must stay a safe thing to do, which is why
the seen-file is not in there (`run_search.py:222-226`). Both are gitignored:
one machine's notification history is not another's.

Every filename carries the product, so a JSON stays identifiable once it is
copied out of its directory. The per-search files are kept rather than deleted
after merging: they are what makes a surprising merged result debuggable.
`excluded.json` is written even when empty — it is the only way to audit a
wrongly dropped bargain (`run_search.py:168-173`).

`notifications.jsonl` appears **only** under `notify: mock`, and only for ads
actually sent: it is the mock transport, not a log (`run_search.py:234-238`,
`telegram.mock_sender:181`).

## Using it

```bash
pip install -r requirements.txt          # curl_cffi, pyyaml, pytest
```

Python 3.10 or newer. `curl_cffi` is not optional — subito sits behind Akamai
Bot Manager, which fingerprints the TLS handshake, and plain `requests` gets a
403 with the very same headers that work from curl (`fetch_html.py:22-26`).

**1. Describe the hunt.** Copy `lab/config/search.yaml` and edit it. Every key
is documented in the file itself; unknown keys are rejected rather than ignored
(`build_urls.load_config:104-109`).

| key | effect | doc |
|---|---|---|
| `name` | the product; becomes `q=` — required | `SEARCH_PARSING.md` |
| `website`, `category` | the fan-out; empty means subito and all categories | `SEARCH_PARSING.md` |
| `area`, `price_min`, `reference_price`, `delivery`, `title_only` | the rest of the URL | `SEARCH_PARSING.md` |
| `filter_accessories`, `exclude_vocabulary` | the accessory filter | `FILTERING.md` |
| `keywords`, `filter_content`, `content_match_all` | the per-ad page check | `CONTENT_FILTER.md` |
| `notify` | `true`, `false`, or `"mock"` | `NOTIFICATION.md` |
| `state_file` | where `last_check` lives | `CUTOFF.md` |

**2. Create the recency marker.** A missing marker is an error, not an empty
one: without it every ad on the page counts as new, which is the flood the
marker exists to prevent.

```bash
python3 lab/orchestrator/run_search.py lab/config/search.yaml --init-state
```

This runs the searches, writes `last_check` from the newest ad it saw, and
stops before notifying. It refuses to write a marker from a half-failed run
(`run_search.py:175-192`).

**3. Run it.**

```bash
python3 lab/orchestrator/run_search.py lab/config/search.yaml
```

```
config lab/config/search.yaml
       "iphone 17" · 2 search(es) · -> out/iphone-17/
  ok   subito-telefonia · 30 ads -> iphone-17-subito-telefonia.json
  ok   subito-informatica · 30 ads -> iphone-17-subito-informatica.json
merged 35 unique ads · 0 duplicate(s) dropped
cutoff 30 newer than 2026-08-30 12:00:00 · 5 older, dropped
filter 8 look like accessories, not the product
  drop      20  Cover per Iphone 17 Pro Max
saved  out/iphone-17/iphone-17-merged.json · 27 ads
saved  out/iphone-17/iphone-17-excluded.json · 8 ads
  mock      950  Iphone 17 pro
notify mocked 3 new ad(s)
saved  out/iphone-17/iphone-17-notifications.jsonl
state  last_check -> 2026-08-30 21:38:26 in lab/state/iphone-17.state.yaml
```

| flag | what it does |
|---|---|
| `--out-dir DIR` | where the per-product directory goes (default `out`) |
| `--state-dir DIR` | where the seen-file lives (default `lab/state`) — state the run reads back, not output |
| `--delay SECONDS` | between fetches, and between ad pages (default 2.0) |
| `--init-state` | write the marker from this run and stop |
| `--dry-run-notify` | print the notifications; record nothing, move nothing |

**4. Turn notifications on for real** with `notify: true` plus
`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in the environment. Credentials
never live in the config. `notify: mock` needs neither and behaves identically
in every other respect — ids recorded, limit applied, marker advanced — so the
whole pipeline can be exercised before a bot exists. `NOTIFICATION.md` has the
setup and the mock-versus-dry-run table.

## Running a step on its own

There is no package layout: the orchestrator and the tests put each step's
directory on `sys.path` (`run_search.py:31-34`, `lab/tests/conftest.py`). Every
module is also a command, which is how the parser and the filters get iterated
on without spending requests:

```bash
python3 lab/src/search_parsing/build_urls.py lab/config/search.yaml -o urls.txt
python3 lab/src/scraping/fetch_html.py "$(head -1 urls.txt)" -o page.html
python3 lab/src/json_parsing/parse_ads.py page.html -o ads.json
python3 lab/src/json_parsing/merge_ads.py out/iphone-17/ -o merged.json
python3 lab/src/filtering/filter_ads.py merged.json --config lab/config/search.yaml
python3 lab/src/filtering/content_filter.py kept.json --keywords garanzia
python3 lab/src/notifications/telegram.py kept.json --seen seen.json --dry-run
```

`fetch_html.py` saves the page to disk precisely so a parser change costs no
request. The orchestrator keeps the HTML in memory instead — it is one process,
so there is nothing to hand over.

## When it fails

A failing search does not abort the run: the others continue, the merge covers
whatever succeeded, and the exit code is 1 so a caller notices
(`run_search.py:119-125`). A search that fails writes no file, so a stale JSON
from a previous run is never merged as if it were fresh.

| exit 1 | where |
|---|---|
| config missing, or an unknown/invalid key | `run_search.py:88-93` |
| `state_file` set but no readable `last_check` | `run_search.py:88-93` |
| every search failed — nothing to merge | `run_search.py:133-135` |
| the accessory vocabulary is missing or empty | `run_search.py:148-152` |
| Telegram refused the message, or no credentials | `run_search.py:244-247` |
| some searches failed; the marker is held | `run_search.py:278-286` |

Two filters deliberately fail *towards* showing you the ad: an ad whose date
cannot be read survives the cutoff (`cutoff.py:83-94`), and an ad whose page
cannot be fetched survives the content filter, counted separately so the report
says so (`content_filter.py:54-60`). A page that cannot be read is not evidence
against the ad.

## Tests

```bash
python3 -m pytest lab/tests/
```

181 tests, no network anywhere — the transports are injected, so the suite
exercises the real decision code against doubles. 178 pass and 3 are `xfail`,
marking title shapes the accessory filter is known to miss (`FILTERING.md`).

| file | tests | covers |
|---|---|---|
| `test_config.py` | 20 | key validation, defaults, the `notify` spellings |
| `test_content_filter.py` | 18 | keyword matching, unreadable pages, `match_all` |
| `test_cutoff.py` | 24 | the marker's failure modes, the boundary, a two-run cycle |
| `test_filter_ads.py` | 65 | the title rules, the vocabulary, real-data samples |
| `test_run_search.py` | 19 | when the marker advances and when it must not, and where the seen-file lives |
| `test_telegram.py` | 35 | escaping, the seen-file lifecycle, pruning, the limit, the mock |

## Not done yet

- **Only subito is implemented.** `website: [subito, ebay]` builds the subito
  URLs, warns that ebay was skipped, and carries on; a config naming no
  supported site is an error (`build_urls.py:184-192`). Adding a site is adding
  one function to `BUILDERS` (`build_urls.py:172`).
- **Category slugs are not validated before the fetch**, so a typo costs a
  request and is caught by the 404 check (`SEARCH_PARSING.md`).
- **Price is read but not judged.** `reference_price` bounds the search URL;
  nothing yet ranks what comes back as a good deal.
