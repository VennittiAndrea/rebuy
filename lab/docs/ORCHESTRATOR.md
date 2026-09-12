One command runs a configuration end to end.

`lab/orchestrator/run_search.py` chains the steps: read the config, build the
search URLs, fetch and parse each one, merge the results, then drop the ads
that sell an accessory rather than the product (FILTERING.md).

```
$ python3 lab/orchestrator/run_search.py lab/config/search.yaml
config lab/config/search.yaml
       "iphone 17" · 2 search(es) · -> out/iphone-17/
WARN   keywords are not part of the URL (garanzia, perfetto) -- ...
  ok   subito-telefonia · 30 ads -> iphone-17-subito-telefonia.json
  ok   subito-informatica · 30 ads -> iphone-17-subito-informatica.json
merged 35 unique ads · 0 duplicate(s) dropped
filter 8 look like accessories, not the product
  drop      20  Cover per Iphone 17 Pro Max
  ...
       newest 2026-08-30 21:38:26 · oldest 2025-12-20 19:32:38
saved  out/iphone-17/iphone-17-merged.json · 27 ads
saved  out/iphone-17/iphone-17-excluded.json · 8 ads
```

Output is one directory per configuration, named from its `name`:

```
out/iphone-17/
    iphone-17-subito-telefonia.json     one search, one JSON
    iphone-17-subito-informatica.json
    iphone-17-merged.json               de-duplicated, filtered, newest first
    iphone-17-excluded.json             what the accessory filter removed
```

`merged.json` holds what survived the filter; `excluded.json` holds what it
dropped, written even when empty so a wrongly removed ad can be found rather
than guessed at.

Everything under `--out-dir` is derived, and that is the contract: delete the
directory and the next run rebuilds all of it. What the run reads back from
itself -- the `last_check` marker and the seen-file -- goes to `--state-dir`
(default `lab/state`) instead, so wiping `out/` never changes what the next run
announces. See `CUTOFF.md`.

Every filename is `<product>-<site>-<category>.json`, so a JSON stays
identifiable once it is copied out of its directory -- the product is not left
implicit in the path. A result can therefore be traced back to the exact query
that found it. The individual files are kept, not deleted after merging: they
are what makes a surprising merged result debuggable.

Unlike the individual scripts, the orchestrator holds the HTML in memory and
never writes `page.html`: it is one process, so there is nothing to hand over
on disk. Use the standalone scripts when iterating on the parser, which is what
the saved page is for.

## Failure is per-search

A failing search does not abort the run. The others continue, the merge covers
whatever succeeded, and the exit code is 1 so a caller notices:

```
  ok   subito-telefonia · 30 ads -> iphone-15-subito-telefonia.json
FAIL   subito-telefoniaa: no such page on subito (HTTP 404) -- a path segment is wrong.
merged 30 unique ads · 0 duplicate(s) dropped
WARN   1 search(es) failed: subito-telefoniaa
```

A search that fails writes no file, so a stale JSON from a previous run is
never silently merged as if it were fresh. If *every* search fails there is
nothing to merge and the run says so.

`--delay` (default 2.0s) spaces the fetches out. The origin is behind Akamai
and rate-sensitive; a config with several categories is several requests in a
row, which is exactly the pattern that gets noticed.

## Merging

`lab/src/json_parsing/merge_ads.py` also runs standalone, on files or on a
directory:

```
python3 lab/src/json_parsing/merge_ads.py out/iphone-17/ -o out/iphone-17/iphone-17-merged.json
```

Three rules, all verified:

- **One ad per `link`.** The same ad found by two searches counts once.
  Merging a file with itself gives back its own 30 ads, not 60.
- **Newest first.** Ads with no usable date sort last rather than first, so a
  missing date never leads the list.
- **The newest copy wins.** De-duplication happens *after* sorting, so when a
  refetch shows an edited price it is the fresher reading that survives.

Merging a directory skips any file ending in `merged.json` -- matched by suffix
because the orchestrator prefixes it with the product -- so re-running the merge
in place does not double every ad.
