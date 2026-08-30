"""Tests for the accessory filter.

The titles here are real ones from subito, kept verbatim -- odd capitalisation,
trailing spaces and typos included. That is the point: they are the cases the
filter was built against, and paraphrasing them would quietly weaken the suite.
"""

import json
import os

import pytest
from filter_ads import (
    AccessoryFilter,
    Vocabulary,
    VocabularyError,
    _inflect,
    load_vocabulary,
    product_terms,
    split_ads,
)

KEEP, DROP = False, True


@pytest.fixture(scope="session")
def iphone():
    """The shipped vocabulary, so a bad edit to accessories.yaml fails here."""
    return AccessoryFilter("iphone 17")


# --------------------------------------------------------------------------
# Title classification
# --------------------------------------------------------------------------

# (title, expected, why) -- `why` becomes the test id, so a failure names the
# rule that broke rather than a number.
TITLES = [
    # Real accessories seen in the data.
    ("Cover per iPhone 17 Pro Compatibile con MagSafe", DROP, "accessory-then-product"),
    ("Cover per Iphone 17 Pro Max", DROP, "accessory-per-product"),
    ("Custodia tattica Armored Case per Iphone 17 ProMax", DROP, "opens-with-accessory"),
    ("Protezione Schermo Privacy iPhone 17", DROP, "multiword-accessory-no-per"),
    ("Custodia Mage Safe Iphone 17 Just in case", DROP, "two-words-between"),
    ("Cover magesafe Torro per Apple Iphone 17", DROP, "brand-between"),
    ("Cover magesafe Apple TechWoven Case Iphone 17", DROP, "four-words-between"),
    ("freewell Rig kit iPhone 17 Pro + vnd/cpl 3-7 stop", DROP, "camera-rig-priced-like-a-phone"),
    ("Custodis Iphone 17", DROP, "typo-in-the-ending"),
    # Real phones. Every one of these must survive.
    ("iPhone 17 air 256gb", KEEP, "plain-phone"),
    ("iPhone 17 256 GB  + gadget -- Pari al nuovo ", KEEP, "phone-plus-gadget"),
    ("iPhone 17 256GB nero usato garanzia ", KEEP, "phone-with-warranty"),
    ("iPhone 17 PRO + 98% batteria + garanzia ", KEEP, "battery-mentioned-after-product"),
    ("Apple iPhone 17 256gb NUOVO SIGLLATO", KEEP, "brand-prefix"),
    ("iPhone 17 Air 256 GB Bianco – Pari al Nuovo", KEEP, "en-dash"),
    ("Iphone 17 Pro 256 GB perfetto", KEEP, "mixed-case"),
    ("iPhone 17 batteria 100%", KEEP, "accessory-word-after-product"),
    ("iPhone 17 display perfetto", KEEP, "spare-part-word-after-product"),
    # Bundles: the product leads and something is thrown in.
    ("iPhone 17 - 128GB with leather cover", KEEP, "bundle-with"),
    ("iPhone 17 + cover included", KEEP, "bundle-plus"),
    ("iPhone 17 con cover in pelle", KEEP, "bundle-italian-con"),
    ("iPhone 17 Pro Max Box & Accessories", KEEP, "ambiguous-stays"),
    ("Vendo iPhone 17, regalo cover", KEEP, "accessory-trails-the-product"),
    # The bundle rescue is only load-bearing when the accessory sits before a
    # *second* mention of the product -- without rule 1 this one is dropped.
    ("iPhone 17 256GB con cover Apple iPhone inclusa", KEEP, "bundle-rescues-a-second-product-mention"),
    # Rule 3 alone: too far apart for rule 2, caught by "per <product>".
    ("Custodia in vera pelle italiana fatta a mano per iPhone 17", DROP, "compatibility-phrase-only"),
    # The four-word ceiling: the same title without "per" is out of reach, and
    # stays -- widening the window would start dropping ads like this.
    ("Cover nuova mai usata ancora imballata originale iPhone 17", KEEP, "beyond-the-four-word-window"),
    # English, the language the approach came from.
    ("Cover iPhone 17", DROP, "english-accessory-first"),
    ("Cover for iPhone 17", DROP, "english-for"),
    ("Red silicone cover for iPhone 17", DROP, "english-words-between"),
    ("Screen protector compatible with iPhone", DROP, "english-compatible-with"),
    # Inflected forms and plurals.
    ("Custodie per iPhone 17", DROP, "italian-plural-e"),
    ("Cavi per iPhone 17", DROP, "short-word-plural-spelled-out"),
    ("Pellicole iPhone 17", DROP, "plural-no-connector"),
    ("Covers iPhone 17", DROP, "english-plural-s"),
]


@pytest.mark.parametrize(
    "title,expected",
    [(t, e) for t, e, _ in TITLES],
    ids=[why for _, _, why in TITLES],
)
def test_classification(iphone, title, expected):
    assert iphone.is_accessory(title) is expected


def test_recall_bias_holds_overall(iphone):
    """No real phone in the corpus is dropped -- the one-sided bias, as a whole."""
    wrongly_dropped = [t for t, e, _ in TITLES if e is KEEP and iphone.is_accessory(t)]
    assert wrongly_dropped == []


# --------------------------------------------------------------------------
# Ending tolerance
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "word,matches,rejects",
    [
        ("custodia", ["custodia", "custodie", "custodis", "custodio"], ["custodix"]),
        ("cover", ["cover", "covers"], ["cove", "coverx"]),
        ("pellicola", ["pellicola", "pellicole"], ["pellicolx"]),
        # Four letters: exact, so "case" cannot become "casa" ("houses").
        ("case", ["case"], ["casa", "casi", "cases"]),
        ("cavo", ["cavo"], ["cavi", "capo"]),
        ("kit", ["kit"], ["kits", "kia"]),
    ],
)
def test_inflect(word, matches, rejects):
    import re

    pattern = re.compile(rf"^{_inflect(word)}$", re.IGNORECASE)
    for good in matches:
        assert pattern.match(good), f"{word!r} should match {good!r}"
    for bad in rejects:
        assert not pattern.match(bad), f"{word!r} should not match {bad!r}"


# --------------------------------------------------------------------------
# Product anchor
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,expected",
    [
        ("iphone 17", ["iphone"]),          # bare model number carries no signal
        ("dji osmo nano", ["dji", "osmo", "nano"]),
        ("nintendo switch", ["nintendo", "switch"]),
        ("PlayStation 5", ["playstation"]),
        ("tv", ["tv"]),                      # too short to drop: keep it rather than anchor on nothing
    ],
)
def test_product_terms(name, expected):
    assert product_terms(name) == expected


# --------------------------------------------------------------------------
# Vocabulary loading
# --------------------------------------------------------------------------


def test_shipped_vocabulary_loads():
    vocab = load_vocabulary()
    assert len(vocab.accessories) > 50
    assert vocab.compatibility_phrases and vocab.bundle_words
    # The groups are flattened, so a multi-word term must survive intact.
    assert "protezione schermo" in vocab.accessories
    # Console games are accessories; this was the group added from real data.
    assert "giochi" in vocab.accessories


def test_grouped_and_flat_forms_are_equivalent(tmp_path):
    grouped = tmp_path / "grouped.yaml"
    grouped.write_text(
        "accessories:\n  a: [cover]\n  b: [custodia]\n"
        "compatibility_phrases: [per]\nbundle_words: [con]\n",
        encoding="utf-8",
    )
    flat = tmp_path / "flat.yaml"
    flat.write_text(
        "accessories: [cover, custodia]\n"
        "compatibility_phrases: [per]\nbundle_words: [con]\n",
        encoding="utf-8",
    )
    assert load_vocabulary(str(grouped)) == load_vocabulary(str(flat))


def test_json_vocabulary(tmp_path):
    path = tmp_path / "v.json"
    path.write_text(
        json.dumps({"accessories": ["cover"], "compatibility_phrases": ["per"], "bundle_words": ["con"]}),
        encoding="utf-8",
    )
    assert load_vocabulary(str(path)).accessories == ["cover"]


@pytest.mark.parametrize(
    "content,message",
    [
        (None, "not found"),
        ("- just\n- a list\n", "expected a mapping"),
        ("accessories: []\n", "is empty"),
        ("accessories: 42\n", "must be a mapping of groups, or a list"),
    ],
)
def test_bad_vocabulary_is_a_hard_error(tmp_path, content, message):
    """Never a silently disabled filter: that looks like "no accessories found"."""
    path = tmp_path / "v.yaml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(VocabularyError, match=message):
        load_vocabulary(str(path))


# --------------------------------------------------------------------------
# Generalising to another product family
# --------------------------------------------------------------------------

BIKE = Vocabulary(
    accessories=["sella", "catena", "pedali", "copertone", "casco", "lucchetto"],
    compatibility_phrases=["per", "x", "compatibile con"],
    bundle_words=["con", "incluso", "più"],
)


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Sella per bici da corsa", DROP),
        ("Casco per bici da corsa", DROP),
        ("Catena bici da corsa Shimano", DROP),
        ("Bici da corsa Bianchi", KEEP),
        ("Bici da corsa con casco incluso", KEEP),
    ],
)
def test_other_product_family_needs_no_code_change(title, expected):
    filt = AccessoryFilter("bici da corsa", vocabulary=BIKE)
    assert filt.is_accessory(title) is expected


def test_console_games_are_accessories():
    filt = AccessoryFilter("nintendo switch")
    assert filt.is_accessory("giochi per Nintendo Switch") is DROP
    assert filt.is_accessory("Controller per Nintendo Switch") is DROP
    assert filt.is_accessory("Nintendo Switch 2 + 6 giochi ") is KEEP


# --------------------------------------------------------------------------
# Wiring
# --------------------------------------------------------------------------


def test_disabled_filter_keeps_everything():
    filt = AccessoryFilter("iphone 17", enabled=False)
    assert filt.is_accessory("Cover per iPhone 17") is KEEP


def test_split_ads_partitions_and_preserves_order(iphone):
    ads = [{"title": t} for t, _, _ in TITLES]
    kept, dropped = split_ads(ads, iphone)
    assert len(kept) + len(dropped) == len(ads)
    assert kept == [a for a in ads if not iphone.is_accessory(a["title"])]
    assert dropped == [a for a in ads if iphone.is_accessory(a["title"])]


def test_missing_title_is_kept(iphone):
    """An ad with no title is ambiguous, and ambiguous means keep."""
    kept, dropped = split_ads([{"title": None}, {}], iphone)
    assert len(kept) == 2 and dropped == []


# --------------------------------------------------------------------------
# Known limits, recorded so they announce themselves if they ever change
# --------------------------------------------------------------------------


@pytest.mark.xfail(reason="'case' is also Italian for 'houses'; documented in FILTERING.md")
def test_case_collides_with_the_italian_word_for_houses(iphone):
    assert iphone.is_accessory("Vendo case a Milano, cerco iPhone 17") is KEEP


@pytest.mark.xfail(reason="loose endings do not cover typos mid-word; needs fuzzy matching")
@pytest.mark.parametrize("title", ["Covr per iPhone 17", "Cusotdia per iPhone 17"])
def test_mid_word_typos_slip_through(iphone, title):
    assert iphone.is_accessory(title) is DROP
