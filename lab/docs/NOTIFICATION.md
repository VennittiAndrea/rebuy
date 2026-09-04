The user must be notified.

Telegram is the best option as a trade-off between simplicity and effort: no
app to build, no push certificates, no server to receive callbacks. One HTTP
POST per message.

`lab/src/notifications/telegram.py` sends one message per **new** ad, with a
button that opens the listing.

## Setting up the bot

This takes about five minutes and is done entirely inside Telegram.

**1. Create the bot.** Open Telegram and start a chat with
[@BotFather](https://t.me/BotFather) -- the official bot that creates bots.
Send:

```
/newbot
```

It asks for two things, in order:

- a **display name**, anything you like ("Rebuy Watcher");
- a **username**, which must be unique across Telegram and must end in `bot`
  (`rebuy_watcher_bot`).

BotFather then replies with the token:

```
Use this token to access the HTTP API:
8123456789:AAHk3l-Xy7ZqW9vB2nM4pQ6rT8uV0wX1yZ2
```

That token *is* the bot. Anyone holding it can post as your bot, so treat it
like a password. If it leaks, `/revoke` in BotFather issues a new one.

**2. Start a conversation.** A bot cannot message you first -- Telegram
forbids it. Open your new bot (BotFather links to it) and press **Start**, or
send it any message. Until you do, sending will fail with
`Forbidden: bot can't initiate conversation with a user`.

**3. Find your chat id.** With the token in hand, ask Telegram what it has
seen:

```
curl "https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates"
```

In the JSON, look for `message.chat.id`:

```json
{"ok":true,"result":[{"message":{"chat":{"id":987654321,"type":"private"}}}]}
```

`987654321` is your chat id. If `result` is an empty list, you skipped step 2 --
send the bot a message and try again.

**4. Put both in the environment.** Never in the config file: the config is
committed, the token is a credential.

```
export TELEGRAM_BOT_TOKEN=8123456789:AAHk3l-Xy7ZqW9vB2nM4pQ6rT8uV0wX1yZ2
export TELEGRAM_CHAT_ID=987654321
```

**5. Check it without sending anything.**

```
python3 lab/src/notifications/telegram.py out/iphone-17/iphone-17-merged.json \
    --seen out/iphone-17/iphone-17-seen.json --dry-run
```

`--dry-run` prints what would go out and needs no credentials, so it also
verifies the message content before anyone's phone buzzes.

### Sending to a group instead

Add the bot to the group, send a message there, and run `getUpdates` again.
Group chat ids are **negative** (`-1001234567890`); use the value as-is,
minus sign included.

One catch: by default a bot in a group only sees messages that mention it, so
`getUpdates` may look empty. Either mention the bot once (`@rebuy_watcher_bot
hello`), or turn privacy mode off in BotFather with `/setprivacy`. This affects
only *reading*; sending works either way.

## Running it without a bot

You do not need a bot to exercise the pipeline. Set the transport to `mock`:

```yaml
notify: mock
```

The messages are written to `out/<product>/<product>-notifications.jsonl`
instead of being sent, and **everything else behaves exactly as it will for
real**: ids are recorded in the seen-file, the first run still seeds, re-runs
still send nothing, and the limit still applies.

```
$ python3 lab/orchestrator/run_search.py lab/config/search.yaml
cutoff 30 newer than 2026-08-30 12:00:00 · 5 older, dropped
filter 7 look like accessories, not the product
  mock      700  Iphone 17 air
  mock      950  Iphone 17 pro
notify mocked 3 new ad(s)
saved  out/iphone-17/iphone-17-notifications.jsonl
```

Each line is the exact payload that would have been POSTed, so it can be
inspected or diffed rather than merely eyeballed:

```json
{"sent_at": "2026-08-31 07:52:10", "transport": "mock",
 "payload": {"chat_id": "MOCK_CHAT_ID", "parse_mode": "HTML",
             "text": "\ud83d\udce6 <b>New listing</b>\n\n<b>iPhone 17 pro</b>\n...",
             "reply_markup": {"inline_keyboard": [[{"text": "\ud83d\udd17 Open on subito",
                                                    "url": "https://www.subito.it/..."}]]}}}
```

### mock or --dry-run-notify?

They look similar and are not:

| | writes messages | records seen ids | advances `last_check` | needs credentials |
|---|---|---|---|---|
| `notify: mock` | to a JSONL file | **yes** | **yes** | no |
| `--dry-run-notify` | to the terminal | no | no | no |

Use **mock** to test the system: because it advances state, a second run
correctly sends nothing, which is the behaviour most worth checking. Use
**--dry-run-notify** to preview one run without consequences -- it records
nothing *and* leaves the recency marker alone, so it can be repeated and the
ads it previewed are still waiting for the next real run. See `CUTOFF.md`.

Switch to `notify: true` once the bot exists; nothing else changes.

## Running it for real

Turn it on in the search config:

```yaml
notify: true
```

The orchestrator then notifies at the end of a run, after merging and
filtering, so only ads that survived the accessory filter are sent:

```
$ python3 lab/orchestrator/run_search.py lab/config/search.yaml
...
saved  out/iphone-17/iphone-17-merged.json · 26 ads
notify sent 3 new ad(s)
```

`--dry-run-notify` runs the whole pipeline but prints the notifications instead
of sending them.

## Only new ads, and what that costs

Every ad has a stable `id` (the number at the end of its URL). The ids already
announced are kept in `out/<product>/<product>-seen.json`, so a pipeline run on
a schedule announces each listing exactly once. Without that, every run would
repost all 26 ads and the notifications would stop being read within a day.

Three behaviours follow from this, all deliberate:

- **The first run sends nothing.** It records the ids and says so. Otherwise
  turning notifications on would deliver your entire search history at once.
  Delete the seen-file to start over.
- **A failed send does not lose what was delivered.** Ids are written one at a
  time as each message goes out, so if Telegram rate-limits halfway through,
  the next run resumes rather than repeating.
- **A dry run records nothing**, so it never makes a real ad look already-sent.

### The seen-file is a retry buffer, not a history

It does not grow without limit, because an id is only worth keeping while its ad
could *still reach the notifier* -- that is, while the ad is newer than
`last_check`. Once the marker has moved past it, the recency cutoff drops the ad
before the notifier ever sees it, and the id is dead weight.

```json
{ "659009160": "2026-08-31 17:51:29" }
```

Each id maps to its ad's date so the file can answer that question about itself.
After every run that advances the marker, `prune_seen` drops the entries the
cutoff now covers:

```
state  last_check -> 2026-08-31 17:51:29 in lab/config/iphone-17.state.yaml
prune  47 id(s) the cutoff now covers · 0 kept in iphone-17-seen.json
```

Zero is the normal result. The marker is set to the newest ad of the run, so
after a clean run *no* announced ad is newer than it and the file empties. It
only holds anything when the marker was held -- a refused send, a failed search
-- and then it holds exactly the ads awaiting the retry. See `CUTOFF.md`.

Two things are never pruned: an ad whose `date` is unreadable, because it passes
the cutoff on every run and its id is the only thing stopping it being
re-announced; and nothing at all when the marker did not move.

**Older seen-files are bare lists of ids.** They are read normally -- duplicates
are still suppressed on the run that reads one -- and cleared by that run's
prune. Safe, because the scheme that wrote them advanced the marker on every
run, so all their ads are already behind it.

## The message

```
📦 New listing

iPhone 17 256GB nero usato garanzia
💰 770 EUR
🏷 Telefonia
📍 Faenza (Ravenna)
🕒 2026-08-30 21:38:26 · privato

[ 🔗 Open on subito ]
```

The link is an inline button rather than text: it keeps the message short and
gives one obvious tap target. Category, price and link are the fields this
document originally specified; title, location and seller type were added
because a price with no title cannot be acted on. `is_company` shows as
`negozio` or `privato`.

Every field is HTML-escaped. Ad titles contain `&` and `<` often enough that
skipping this breaks messages in production, not in testing.

## The limit

At most 20 ads are sent per run. Ads beyond that are **marked as seen and
skipped, not queued** -- the newest are kept and the oldest dropped, with a
warning. A backlog of stale finds arriving days later is worse than not being
told about them.

It should only trigger if the seen-file is deleted or a search is widened
sharply. If it fires regularly, the run interval is too long.

## Failure messages

| what you see | what it means |
|---|---|
| `set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID` | step 4 not done in this shell |
| `HTTP 401: Unauthorized` | the token is wrong or was revoked |
| `bot can't initiate conversation` | step 2 not done -- message the bot first |
| `HTTP 400: chat not found` | wrong chat id, or the minus sign was dropped from a group id |
| `HTTP 429: Too Many Requests` | rate-limited; already-sent ads are recorded, so just run again |

## Tests

`lab/tests/test_telegram.py`, 35 tests, no network: escaping, what counts as
new, the seen-file lifecycle, pruning and the legacy list format, the limit,
dry-run isolation, a mid-run send failure leaving delivered ads recorded, and
the mock transport -- including one test that fails if the mock so much as
reaches for `requests.post`.

`lab/tests/test_config.py` covers the `notify` key itself. `notify: 1` is
rejected rather than quietly read as true, which it would be under a plain
equality check since Python counts `1 == True`. YAML's own spellings of true
(`yes`, `on`) are accepted, because PyYAML has already turned them into
booleans before the check sees them.
