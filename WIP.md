# WIP: several searches, per-search state, shared vocabularies, Telegram topics

Hand-off for whoever (person or new chat) picks this branch up. It says what
is done, what state the tree is in, what the plan is and what to do next.
Delete this file in the commit that finishes the work.

## Where things stand

Branch `WIP/spike/get_request` (the older `spike/get_request` on the remote
stops before the WIP commits).

**Done and working, up to `e696f10`.** One search config drives a full hunt on
subito.it: build URLs -> fetch (curl_cffi, Chrome TLS fingerprint) -> parse
`__NEXT_DATA__` -> merge -> `last_check` cutoff -> accessory filter -> optional
per-ad content filter -> Telegram notify (real, mock or dry run) -> advance the
marker and prune the seen-file. `lab/docs/README.md` is the map of all of it,
with one document per step. At `e696f10` the suite is 178 passed, 3 xfailed.

**Started, not finished: `8b4f134`.** The configs were moved by hand as the
first move of the plan below:

- `lab/config/search.yaml` -> `lab/config/searches/search.yaml`, with a new
  `accessory_vocabulary: [accessories.yaml]` key;
- `lab/config/accessories.yaml` -> `lab/config/accessories/accessories.yaml`;
- an empty `lab/state/iphone-17/` was created (local only, `lab/state/` is
  gitignored).

No code was changed, so **the tree is broken at the WIP head**: 19 failed,
37 errors, 122 passed, 3 xfailed. Three causes:

| Symptom | Cause |
|---|---|
| every `test_filter_ads.py` vocabulary test errors with `VocabularyError: .../lab/config/accessories.yaml not found` | `DEFAULT_VOCABULARY` still points at the old path (`lab/src/filtering/filter_ads.py:24-25`) |
| `test_run_search.py` runs exit 1 instead of 0 | same missing default vocabulary, reached through `load_vocabulary` |
| `run_search.py lab/config/searches/search.yaml` fails with `unknown key(s): accessory_vocabulary` | `load_config` rejects any key not in `DEFAULTS` (`lab/src/search_parsing/build_urls.py:104-107`); the key is planned (R6) but not implemented |

Also: running `run_search.py` with no argument still looks for
`lab/config/search.yaml` (`lab/orchestrator/run_search.py:68`), and the docs
still name the old paths (`lab/docs/README.md`, `ORCHESTRATOR.md`,
`NOTIFICATION.md`, `FILTERING.md`).

`TODO.md` holds two unrelated ideas (ask a person for info through an AI tool;
learn the average price and cut on the lower ones) and the Telegram topic
setup notes, which the plan below already includes.

## The plan

Status: **proposed brief, never confirmed.** Nothing past "understand" ran:
no approach was chosen and no step implemented. Confirm or amend this first.

**Goal:** the lab runs many product hunts from one command, each with its own
identity, its own state folder and its own Telegram topic, with nothing about
a hunt's state written by hand.

### Why: two silent footguns in the current layout

- `state_file` is a hand-written path in the config, read in `run_search.py`
  (`load_last_check(config["state_file"])`), while the seen-file path is
  derived from the product slug (`seen_path = os.path.join(...)`). Copying a
  config and changing `name:` points the new hunt at the old hunt's marker:
  no error, and its first run drops every ad older than that marker.
- Identity is `_slug(config["name"])`, so two hunts on the same product cannot
  coexist: same `out/`, same seen-file, same marker.

And `--delay` is only a within-process budget. Several cron entries against an
origin behind Akamai Bot Manager defeat it; with `filter_content: true` a hunt
costs `searches + surviving ads` requests. Hence one process running every
hunt sequentially.

### Telegram facts the design rests on

Checked against the live Bot API reference (core.telegram.org/bots/api):

- **The API cannot list forum topics.** Only create / edit / close / reopen /
  delete / unpinAll exist. A bot cannot ask whether topic "iphone 17" exists,
  and creating twice makes two topics with the same name. So
  `message_thread_id` is state we must persist, not something we can find
  again.
- `createForumTopic(chat_id, name, ...)` returns a `ForumTopic` whose
  `message_thread_id` is the handle. The bot must be an administrator with
  the `can_manage_topics` right.
- `sendMessage` takes `message_thread_id` (forum supergroups only).
- The group must be a supergroup with Topics enabled (group Settings ->
  Topics); `Chat.is_forum` says whether it is.
- Getting the chat id: an admin bot receives all group messages, so post
  anything in the group and run
  `curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/getUpdates" | python3 -m json.tool | grep -A3 '"chat"'`.

### Requirements

- **R1 Identity is the config filename stem.**
  `lab/config/searches/iphone-17.yaml` -> id `iphone-17` -> `out/iphone-17/`,
  `lab/state/iphone-17/`. `name` stays what is searched for and what the
  accessory filter anchors on; it no longer names anything on disk.
- **R2 `state_file` is removed.** An old config still carrying it fails with a
  message naming the replacement, rather than being ignored.
- **R3 `--all` runs the directory.** No config argument, or `--all`, means every
  `*.yaml` in `lab/config/searches/`, sorted, in one process; `--delay` spaces
  requests across the whole run. A single config path still runs one hunt.
- **R4 Per-hunt failure is contained.** A failing hunt is reported, the rest
  continue, the process exits 1 naming the failures (today's per-search rule
  lifted one level).
- **R5 State lives in `lab/state/<id>/`**, created on demand:
  `last_check.yaml`, `seen.json`, `telegram.json`. Nothing in it is written by
  hand. `--state-dir` stays the root, default `lab/state`.
- **R6 `accessory_vocabulary:` is a list of filenames** under
  `lab/config/accessories/`. Several files merge (`accessories`,
  `compatibility_phrases`, `bundle_words` concatenate). A missing file is an
  error naming it. `exclude_vocabulary` is gone.
- **R7 The topic is created on first send.** With ads to announce and no stored
  `message_thread_id`, call `createForumTopic(chat_id, name=config["name"])`
  and persist the id in `lab/state/<id>/telegram.json` before the first
  message.
- **R8 Every message carries `message_thread_id`.**
- **R9 A stale thread id recreates.** If Telegram rejects the send because the
  topic is gone: create a new topic, record the id, print `WARN`, deliver.
  Ads already delivered in that batch are not re-sent.
- **R10 Mock and dry run never touch the network**, topic creation included.
  `notify: mock` records the thread id it would use in the JSONL payload;
  `--dry-run-notify` creates no topic and writes no state.
- **R11 Existing iphone-17 state moves**, marker value kept:
  `lab/state/iphone-17.state.yaml` -> `lab/state/iphone-17/last_check.yaml`,
  `lab/state/iphone-17-seen.json` -> `lab/state/iphone-17/seen.json`.
- **R12 Docs follow**: `lab/docs/README.md`, `NOTIFICATION.md` (topics, setup,
  chat id), `CUTOFF.md` and `ORCHESTRATOR.md` (layout, `--all`), and the
  comments in the example config.

### Done when

- [ ] A search's identity is its config filename stem; `out/<id>/` and
      `lab/state/<id>/` derive from it, and no config names a state path
- [ ] `run_search.py --all` runs every config in `lab/config/searches/`
      sequentially in one process, one shared `--delay` budget
- [ ] One failing hunt does not stop the others; exit 1 names which failed
- [ ] `accessory_vocabulary:` lists files under `lab/config/accessories/`,
      and several vocabularies merge
- [ ] A search's first notification creates its topic; later runs reuse the
      stored `message_thread_id`
- [ ] `notify: mock` and `--dry-run-notify` never reach the network
- [ ] The iphone-17 marker keeps its value under the new layout
- [ ] The suite passes and covers each new behaviour; `lab/docs/` reflects it

### Accepted when

```
$ python3 lab/orchestrator/run_search.py --all
config lab/config/searches/iphone-17.yaml
       "iphone 17" · 2 search(es) · -> out/iphone-17/
  ok   subito-telefonia · 30 ads -> iphone-17-subito-telefonia.json
  ...
notify sent 3 new ad(s) · topic "iphone 17" (thread 42)
config lab/config/searches/<second-product>.yaml
  ...
2 search config(s) · 0 failed

$ ls lab/state/iphone-17/
last_check.yaml  seen.json  telegram.json

$ python3 -m pytest lab/tests/        # all pass, incl. multi-config, vocabulary-merge, topic tests
```

On the real group, with `notify: true` and the bot in place: the first run
creates a topic "iphone 17" and the ads arrive in it; a second run re-sends
nothing and creates no second topic; deleting the topic by hand and running
again prints `WARN`, creates a fresh topic, delivers, and `telegram.json`
holds the new thread id.

Priority: correctness first, then architecture. A hunt that floods, loses ads
or silently shares another hunt's state is worse than one a day late.

### Out of scope

More than one group or a per-search `chat_id`; topic icons, colours, close,
reopen, rename, delete; a shared `defaults.yaml`; running hunts in parallel
(sequential is what gives `--delay` meaning); ebay, price ranking and the rest
of "Not done yet" in `lab/docs/README.md`; migrating any state other than the
iphone-17 pair. No new runtime dependency expected: Telegram is plain HTTPS
POSTs with `curl_cffi`, as `telegram.py` already does.

### Open assumptions (to confirm)

- **A1** The topic name is `config["name"]` verbatim ("iphone 17"), no
  override key.
- **A2** State filenames drop the product prefix (`last_check.yaml`,
  `seen.json`, `telegram.json`): the folder carries the identity.
- **A3** `TELEGRAM_CHAT_ID` stays one environment variable for all hunts;
  credentials never enter a config.
- **A4** The group is a forum supergroup and the bot holds `can_manage_topics`
  (user to set up, with the chat id); the code reports the API's refusal
  rather than pre-checking.
- **A5** Telegram's error for a send to a deleted topic is **not documented**.
  Build R9 against the live response and record the real error string; until
  then the detection rule is an assumption and the tests use a double.
- **A6** `lab/config/searches/search.yaml` is renamed to `iphone-17.yaml`,
  since under R1 the filename is the identity.

## Next steps

1. Confirm or amend the brief above (A1-A6 in particular).
2. Choose the approach and split it into testable steps. A natural order:
   R6 vocabulary list + merge (this alone turns the suite green again) ->
   R1/R2/R5 identity and state layout -> R11 migration -> R3/R4 `--all` ->
   R7-R10 topics -> R12 docs.
3. Tests first for each step; the suite runs offline (transports injected).
4. Ask the user for the supergroup chat id and bot setup before the real
   Telegram run.

## Things to know before touching the code

- **State does not travel with the repo.** `lab/state/` and `out/` are
  gitignored. On a fresh clone there is no marker: create it with
  `--init-state`. The marker on the original machine was
  `last_check: "2026-09-03 18:50:29"` with an empty seen-file `{}`; to honour
  R11 on a new machine, write that value into `lab/state/iphone-17/last_check.yaml`.
- **subito.it 403s are the TLS fingerprint, not headers.** Plain `requests`
  with full Chrome headers still gets 403 from Akamai; curl and
  `curl_cffi` with `impersonate="chrome"` pass. Do not "fix" a 403 by adding
  headers.
- `curl_cffi.requests` does not re-export `RequestException`; import it from
  `curl_cffi.requests.exceptions`.
- In a sandbox that hides certifi's `cacert.pem`, curl_cffi fails with
  `CurlError (77)`; set `CURL_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt`
  (honoured in `fetch_html.py`).
- **Docs house style in `lab/docs/`:** open with a one-sentence thesis line,
  no H1; `##` sections phrased as claims; ASCII `--` in prose, `·` in
  transcripts; transcripts are real captured output; most files end with
  `## Tests` naming the test file and its count.
- **Line-number citations in the docs go stale silently.** Re-check every
  `run_search.py:NN` (grep the anchor text) before shipping a doc change.
- Mermaid diagrams cannot be rendered locally (Node 12; `mmdc` needs >= 18),
  so their syntax is eyeballed; GitHub's renderer is the first real check.

## Resume

```bash
git fetch origin && git switch WIP/spike/get_request
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q lab/tests      # expect the 19 failed / 37 errors above
```
