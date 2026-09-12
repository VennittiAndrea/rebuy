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
state_file: lab/state/iphone-17.state.yaml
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

### ...in `lab/state/`, with the seen-file

`lab/state/` holds what a run **reads back from itself** -- the marker and the
seen-file, the two halves of one mechanism, pruned against each other after
every run that advances the marker. They belong together and they belong outside
both of the directories around them:

| | written by | read by | safe to delete |
|---|---|---|---|
| `lab/config/` | you | the run | no -- it is the search |
| `lab/state/` | the run | the run | no -- see below |
| `out/` | the run | you | yes, the next run rebuilds it |

Not in `lab/config/`, because a run rewrites it and would trample comments you
were editing. Not in `out/`, because everything there is derived and `rm -rf out/`
has to stay harmless -- state living in a directory you are invited to wipe is a
trap. Deleting `lab/state/` is recoverable but not free: the run refuses to start
without a marker, and a missing seen-file re-seeds silently and announces nothing
that run.

The whole directory is gitignored. It is state, not configuration, and one
machine's notification history is not another's.

## No marker, no run

```
$ python3 lab/orchestrator/run_search.py lab/config/search.yaml
FAIL   lab/state/iphone-17.state.yaml not found -- run with --init-state to create it
```

This is deliberate. Without a marker every ad on the page looks new, which is
exactly the flood the marker exists to prevent. The check happens **before any
fetching**, so a missing marker costs no requests.

Create it with a full run that stops before notifying:

```
$ python3 lab/orchestrator/run_search.py lab/config/search.yaml --init-state
merged 35 unique ads · 0 duplicate(s) dropped
saved  out/iphone-17/iphone-17-merged.json · 26 ads
state  last_check -> 2026-08-30 21:38:26 in lab/state/iphone-17.state.yaml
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

The comparison is strict: an ad is kept only if it is **newer** than the marker.
Since the marker is the newest ad of the previous run, that ad sits exactly on
the boundary and is dropped -- it was already handled. Keeping it would
re-present the same listing on every run for as long as it stayed on the page.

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
notify sent 17 new ad(s)
state  last_check -> 2026-08-30 21:38:26
```

## When the marker is written

**Last, after the notification, and only if the run took responsibility for the
ads.** The marker is what hides an ad from the next run, so moving it early
means a run can make ads invisible without anyone having been told about them.

| Outcome of the run | Marker |
|---|---|
| ads sent, seeded, or suppressed by the limit | advances |
| notifications turned off | advances -- there is nothing to be responsible for |
| Telegram refused the send | **held**, and the run exits 1 |
| any search failed to fetch | **held**, and the run exits 1 |
| `--dry-run-notify` | **held** -- a preview records nothing |
| `--init-state` | written immediately, then the run stops before notifying |
| `--init-state` after a failed search | **not written**, and the run exits 1 |

A failed search is not a partial success. If `subito-informatica` 403s while
`subito-telefonia` works, the run never saw informatica's ads -- advancing the
marker on telefonia's newest would hide informatica's whole window from the next
run, and the strict comparison would drop them for good. So any failure holds
the marker and the run exits 1, naming which search failed and where the marker
stayed:

```
  ok   subito-telefonia · 30 ads -> iphone-17-subito-telefonia.json
FAIL   subito-informatica: HTTPError: 403
...
FAIL   1 of 2 search(es) failed: subito-informatica -- reason(s) above
       last_check held at 2026-08-30 15:38:26; rerun when it works. Advancing it
       would drop whatever the failed search(es) would have returned
```

**The ads that *were* found are still announced.** Holding the marker does not
mean throwing the run away: telefonia's finds go out, their ids go into
`seen.json`, and the rerun that fixes informatica does not repeat them. Same
composition as the refused send below.

This is also the only time `seen.json` holds anything. It is pruned against the
marker after every run that advances it, so in steady state it is empty and the
cutoff does all the work on its own -- see `NOTIFICATION.md`.

`--init-state` is the exception that writes nothing at all: there is no previous
marker to fall back on, so a first marker set from half a run would hide the
missing half permanently.

The refused-send case is the one that matters, and it is why the seen-file and
the marker are both needed. A send dies at ad 7 of 20: ads 1-6 are already in
`seen.json`, written one at a time as they went out, and the marker has not
moved. The next run's cutoff re-admits all 20, the seen-file silences the first
6, and 7-20 go out. No duplicates, nothing lost.

## Standalone

```
python3 lab/src/filtering/cutoff.py ads.json --state s.yaml -o recent.json
python3 lab/src/filtering/cutoff.py ads.json --state s.yaml --init-state
```

## Ads that fail towards being shown

An ad whose `date` cannot be parsed is **kept**, not dropped -- the same
one-sided bias as the accessory filter: with nothing to compare, showing the ad
beats losing it. Every ad observed so far carries a full timestamp, so this is
a guard rather than a path that runs.

The boundary is the one place the bias does *not* apply: an ad exactly at the
marker is dropped, because the marker means "already seen", not "unknown".

## Tests

`lab/tests/test_cutoff.py`, 24 tests: the marker's failure modes, quoted and
unquoted YAML timestamps, the boundary, undatable ads, the high-water mark, and
a two-run cycle proving ads do not come back.

`lab/tests/test_run_search.py`, 10 tests, no network: when the orchestrator
advances the marker and when it must not -- a refused send, a failed search, a
dry run, `--init-state`, and notifications turned off -- plus one proving a
partial run still announces what it found, and two on the seen-file it leaves
behind.
