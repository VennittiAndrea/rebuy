A search run should only look at what has appeared since the last one.

`last_check` records where the previous run got to. Ads older than it are
dropped after merging, so the pipeline works on a window rather than
re-examining the same page every time.

## It lives in its own file

The marker is rewritten by the code after every run, so it must not sit in the
config you hand-edit -- a run would reformat your comments and could lose an
edit made while it was working. The search config only points at it:

```yaml
# lab/config/search.yaml
state_file: lab/config/iphone-17.state.yaml
```

And that file holds nothing else:

```yaml
# Rewritten after every run. Ads older than this are dropped.
# It is the newest ad seen, not the wall clock, so the marker
# and the ads it is compared against share one clock.
last_check: "2026-08-30 21:38:26"
```

One file per search. It is machine-owned: anything you write in it beyond the
marker is lost on the next run, which is why the two are separate.

`*.state.yaml` is gitignored -- it is state, not configuration.

## No marker, no run

```
$ python3 lab/orchestrator/run_search.py lab/config/search.yaml
FAIL   lab/config/iphone-17.state.yaml not found -- run with --init-state to create it
```

This is deliberate. Without a marker every ad on the page looks new, which is
exactly the flood the marker exists to prevent. The check happens **before any
fetching**, so a missing marker costs no requests.

Create it with a full run that stops before notifying:

```
$ python3 lab/orchestrator/run_search.py lab/config/search.yaml --init-state
merged 35 unique ads · 0 duplicate(s) dropped
saved  out/iphone-17/iphone-17-merged.json · 26 ads
state  last_check -> 2026-08-30 21:38:26 in lab/config/iphone-17.state.yaml
```

Leaving `state_file` out of the config turns the whole mechanism off and the
run behaves as before.

## Why the newest ad, not the clock

`last_check` is set to the **newest ad timestamp seen in the run**, not to the
time the run happened. Those are nearly the same thing -- 170 seconds apart when
measured -- but only while the machine runs on Italian time.

subito writes ad dates in Europe/Rome local time with no offset in the string.
A machine an hour ahead would write a marker an hour in the future and silently
drop an hour of real ads on the next run. Taking the mark from the data keeps
the marker and the ads it is compared against in one clock, and the question
never arises.

The cost is that the newest ad repeats once: it sits exactly at the boundary
and the comparison keeps it. That is the safe direction, and notifications
de-duplicate by id anyway.

If a run finds nothing datable, the marker is left alone rather than advanced
past ads that were never seen.

## Where it sits in the run

```
fetch → parse → merge → cutoff → accessory filter → notify
```

Recency first: there is no point judging the title of an ad that was already
handled yesterday. The marker is taken from the merged set *before* the cutoff,
so it advances to the newest ad that existed, not merely the newest one kept.

```
merged 35 unique ads · 0 duplicate(s) dropped
cutoff 23 newer than 2026-08-30 15:38:26 · 12 older, dropped
filter 6 look like accessories, not the product
state  last_check -> 2026-08-30 21:38:26
notify sent 17 new ad(s)
```

## Standalone

```
python3 lab/src/filtering/cutoff.py ads.json --state s.yaml -o recent.json
python3 lab/src/filtering/cutoff.py ads.json --state s.yaml --init-state
```

## Ads that fail towards being shown

An ad whose `date` cannot be parsed is **kept**, not dropped -- the same
one-sided bias as the accessory filter. An ad exactly at the marker is kept
too. Both choices lose a little redundancy rather than risk losing a listing.

## Tests

`lab/tests/test_cutoff.py`, 24 tests: the marker's failure modes, quoted and
unquoted YAML timestamps, the boundary, undatable ads, the high-water mark, and
a two-run cycle proving ads do not come back.
