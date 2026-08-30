A search for "iphone 17" returns covers, cases and screen protectors.

They match because they genuinely say "iPhone 17" in the title, so no keyword
test can separate them -- both the phone and its cover contain the product
name. What separates them is **where** the words sit: an accessory word
standing *before* the product means the ad sells the accessory and names the
product only as compatibility.

`lab/src/filtering/filter_ads.py` applies that structural test to the title.

## The bias is one-sided, on purpose

When a title is ambiguous the ad is **kept**. A false positive costs a glance;
a discarded bargain is gone and you never learn it existed. Every rule below
was chosen to fail towards keeping.

Nothing is deleted either: the orchestrator writes the dropped ads to
`<product>-excluded.json`, so a wrongly filtered ad can be found rather than
merely suspected.

## The rules, in order

1. **Product first, with an extra -> keep.** `iPhone 17 + gadget`,
   `iPhone 17 PRO + 98% batteria + garanzia`. The product leads the title and
   something is thrown in with it; that is the phone being sold. Checked first
   so it can rescue a title the later rules would drop.
2. **Accessory word, then the product within four words -> drop.**
   `Cover per iPhone 17`, `Protezione Schermo Privacy iPhone 17`,
   `Cover magesafe Apple TechWoven Case Iphone 17`.
3. **Title opens with an accessory word *and* names the product as
   compatibility -> drop.** `Custodia tattica Armored Case per Iphone 17`.
4. Anything else -> keep.

The product anchor comes from the config's `name`: "iphone 17" anchors on
`iphone` alone. The model number is deliberately dropped, because titles write
it inconsistently ("17 Pro", "17pro", "17 Air") and the family name is the part
that always appears.

## The words are Italian

This is the part a translated example gets wrong. The ads say `Cover per`,
`Custodia`, `Pellicola`, `Protezione Schermo`, `Caricabatterie`, and use `per`
and `x` where English uses "for". English terms still appear mixed into the
same titles -- `Custodia tattica Armored Case` -- so both languages are in the
shipped vocabulary.

## The vocabulary is a config file

All three word lists live in `lab/config/accessories.yaml`, not in the code, so
a new product family or a new language is an edit rather than a patch:

```yaml
accessories:
  protective: [cover, custodia, case, guscio, ...]
  screen:     [pellicola, vetro temperato, protezione schermo, ...]
  power:      [caricabatterie, alimentatore, powerbank, ...]
  console:    [gioco, giochi, controller, joystick, volante]
compatibility_phrases: [per, x, compatibile con, for, ...]
bundle_words:          [con, incluso, più, with, ...]
```

82 terms across nine groups. The groups are for the reader -- the filter
flattens them -- so add one when a product family brings its own accessories.
A flat list under `accessories:` works too.

`compatibility_phrases` and `bundle_words` are separate because they are
language, not product: moving to a German or English marketplace means
replacing those two lists and nothing else.

A search can point at its own file, which is how one product family stops
polluting another:

```yaml
exclude_vocabulary: lab/config/bici.yaml
```

Verified end to end: an 11-term bicycle vocabulary drops `Sella per bici da
corsa`, `Casco per bici da corsa` and `Catena bici da corsa Shimano` while
keeping `Bici da corsa Bianchi` and `Bici da corsa con casco incluso` -- with
no code change.

A missing, empty or malformed vocabulary file is a hard error naming the file,
never a silently disabled filter.

## Adding terms

There is one place: the vocabulary file. A word needed for every search goes in
the group it belongs to; a word needed for one product family goes in that
family's own file, named by `exclude_vocabulary`.

The search config carries no word list of its own. It briefly had an
`exclude_keywords` key, and having two places to write an accessory word was
worse than having one -- the search config now only says *whether* to filter:

```yaml
filter_accessories: false
```

## Endings are matched loosely

Italian inflects on the last letter -- `custodia`/`custodie`,
`pellicola`/`pellicole` -- and that same last letter is where sellers typo.
A real ad in the data read **`Custodis Iphone 17`**.

So a keyword of five letters or more matches with any vowel or `-s` in its
final slot: `custodia` also catches `custodie`, `custodio` and `custodis`;
`cover` also catches `covers`. One rule, no similarity threshold to tune, and
it covers plurals and end-of-word typos together.

Words of four letters or fewer are matched exactly, deliberately: on a short
word the final letter carries too much of the identity, and `case` must not
start matching `casa` ("houses"). The price of that is spelling out the odd
plural -- `cavi` sits next to `cavo` in the vocabulary file for exactly this reason.

This does not catch a typo in the *middle* of a word (`covr`, `cusotdia`).
Fuzzy matching would; see "Known limits".

## Measured on real data

35 ads for "iphone 17", from two categories:

```
filter 9 look like accessories, not the product
  drop       7  Custodis Iphone 17
  drop      30  Cover magesafe Torro per Apple Iphone 17
  drop      20  Cover per Iphone 17 Pro Max
  drop      20  Custodia Mage Safe Iphone 17 Just in case
  drop      40  Cover magesafe Apple TechWoven Case Iphone 17
  drop      13  Protezione Schermo Privacy iPhone 17
  drop       8  Custodia tattica Armored Case per Iphone 17 ProMax
  drop       5  Cover per iPhone 17 Pro Compatibile con MagSafe
  drop     190  freewell Rig kit iPhone 17 Pro + vnd/cpl 3-7 stop
saved  out/iphone-17/iphone-17-merged.json · 26 ads
```

9 accessories dropped, 26 phones kept. The survivors run 699-1000 EUR: the
whole 5-190 EUR accessory band went, and nothing above it was touched.

The vocabulary itself was mined rather than invented -- six searches
(`iphone 17`, `playstation 5`, `macbook pro`, `airpods`, `apple watch`,
`nintendo switch`), reading the titles priced well below their search median.
That is where `cuffie`, `volante`, `giochi per Nintendo Switch` and `Solo Case
Airpods` came from, and it is what a new marketplace or product family needs
repeating for.

## Tests

```
python3 -m pytest lab/tests/
```

65 tests: 35 title classifications, the ending rule, the product anchor,
vocabulary loading and its four failure modes, the bicycle vocabulary, and the
wiring. The titles are real ones from subito, kept verbatim -- odd
capitalisation, trailing spaces and the `Custodis` typo included -- because
paraphrasing them would quietly weaken the suite.

Three of them exist to pin a single rule that nothing else reaches:

| title | pins |
|---|---|
| `iPhone 17 256GB con cover Apple iPhone inclusa` | the bundle rescue -- the accessory sits before a *second* product mention, so without rule 1 this is dropped |
| `Custodia in vera pelle italiana fatta a mano per iPhone 17` | rule 3 alone: too far apart for rule 2, caught by `per <product>` |
| `Cover nuova mai usata ancora imballata originale iPhone 17` | the four-word ceiling: widening the window starts dropping ads like this |

The suite was checked by mutation rather than by counting assertions: eleven
deliberate breakages of the filter -- removing each rule, moving the inflection
threshold either way, narrowing and widening the word gap, blanking each word
list, dropping the empty-vocabulary error, un-flattening the groups -- and all
eleven were caught. The first three of those titles were added precisely
because an earlier run of that exercise showed three mutations surviving.

Two known limits are recorded as `xfail`, so they announce themselves if they
ever start passing rather than sitting as prose no one re-reads.

## Price is the other half, and it is cheaper

The accessory band sat at 5-190 EUR against phones at 699+. A `price_min` in
the config becomes `ps=` in the URL, so subito never sends those ads at all --
no bandwidth, no parsing, no filtering. Use it when the gap is that clean.

The title filter earns its place where price cannot: a 190 EUR camera rig for
an iPhone 17 sits inside the plausible range for a damaged or older handset,
and only the title reveals it.

## Known limits

- **Title only.** The description is not fetched, so an accessory with a bare
  title ("Ricambio originale") is judged on that alone.
- **Typos inside a word slip through.** Loose endings catch `Custodis`, not
  `covr` or `cusotdia`. Fuzzy similarity would, but the threshold has to be
  ~0.85, not the intuitive 0.90: `custodis` vs `custodia` scores 0.875. Below
  0.85 real Italian words start colliding -- `carica`/`carina` 0.833,
  `casa`/`case` 0.750. It is a token-level rewrite of the matcher, not a
  setting, and the vocabulary fix removed the cases that motivated it.
- **`case` is also Italian for "houses".** A title like "Vendo case a Milano,
  cerco iPhone 17" would be dropped. Contrived, but the collision is real.
- **Four words** is the assumed maximum gap between accessory word and product.
  A longer preamble slips through -- deliberately, since widening it starts
  dropping real ads.
- **`kit` and `accessori` are broad.** They catch the camera rig, but a genuine
  "iPhone 17 kit completo" would be dropped unless the product leads the title.
  Rule 1 covers the common phrasing; check `<product>-excluded.json` if a
  search looks thin.
