"""Drop ads that sell an accessory *for* the product rather than the product.

A search for "iphone 17" returns covers, cases and screen protectors, because
they all mention "iPhone 17" in the title. Keyword matching alone cannot tell
them apart -- both say "iPhone 17". The structure of the title can: an
accessory word standing *before* the product is the giveaway.

The bias is deliberate and one-sided: when a title is ambiguous the ad is kept.
A false positive costs a glance; a discarded bargain is gone.

Usage:
    python3 filter_ads.py merged.json --config search.yaml -o kept.json
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field

# The vocabulary lives in config, not here, so a new product family or another
# language is a config change rather than a code change.
DEFAULT_VOCABULARY = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "config", "accessories.yaml")
)


class VocabularyError(Exception):
    """The vocabulary file is missing or malformed; the message says which."""


@dataclass
class Vocabulary:
    """The three word lists the title rules match against."""

    accessories: list[str] = field(default_factory=list)
    compatibility_phrases: list[str] = field(default_factory=list)
    bundle_words: list[str] = field(default_factory=list)


def _load_mapping(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        if path.endswith((".yaml", ".yml")):
            try:
                import yaml
            except ImportError:
                raise VocabularyError("YAML vocabulary needs pyyaml: pip install pyyaml")
            raw = yaml.safe_load(handle)
        else:
            raw = json.load(handle)
    if not isinstance(raw, dict):
        raise VocabularyError(f"{path}: expected a mapping at the top level")
    return raw


def load_vocabulary(path: str | None = None) -> Vocabulary:
    """Read the accessory vocabulary. `accessories` may be grouped or flat."""
    path = path or DEFAULT_VOCABULARY
    try:
        raw = _load_mapping(path)
    except FileNotFoundError:
        raise VocabularyError(f"{path} not found")

    groups = raw.get("accessories") or {}
    if isinstance(groups, dict):
        # Groups are for the reader; the filter only needs the flat list.
        accessories = [word for group in groups.values() for word in (group or [])]
    elif isinstance(groups, list):
        accessories = groups
    else:
        raise VocabularyError(f"{path}: 'accessories' must be a mapping of groups, or a list")

    if not accessories:
        raise VocabularyError(f"{path}: 'accessories' is empty")

    return Vocabulary(
        accessories=accessories,
        compatibility_phrases=raw.get("compatibility_phrases") or [],
        bundle_words=raw.get("bundle_words") or [],
    )


def _inflect(word: str) -> str:
    """Match a word whatever its final letter is.

    Italian inflects on the ending -- custodia/custodie, cavo/cavi,
    pellicola/pellicole -- and the same slot is where sellers typo
    ("Custodis"). Allowing any vowel or -s there covers plurals and that whole
    class of misspelling without a similarity threshold to tune.

    Only from five letters up: on a short word the last letter carries too much
    of its identity, and `case` must not become `casa` ("houses").
    """
    if len(word) < 5:
        return re.escape(word)
    if word[-1] in "aeiou":
        return re.escape(word[:-1]) + "[aeious]"
    return re.escape(word) + "s?"


def _alternation(terms: list[str], inflect: bool = True) -> str:
    """Regex alternation over terms, longest first so the longest wins.

    Multi-word terms tolerate any run of whitespace between their words.
    """
    render = _inflect if inflect else re.escape
    parts = [r"\s+".join(render(w) for w in t.split()) for t in terms if t.strip()]
    parts.sort(key=len, reverse=True)
    return "(?:" + "|".join(parts) + ")"


def product_terms(name: str) -> list[str]:
    """The words of the search name worth anchoring on.

    "iphone 17" -> ["iphone"]: the model number is dropped because a title may
    write it differently ("17 Pro", "17pro"), and the family name is what
    reliably appears. Words shorter than three characters go for the same
    reason.
    """
    words = [w for w in re.findall(r"\w+", name.lower()) if len(w) >= 3 and not w.isdigit()]
    return words or [name.strip().lower()]


class AccessoryFilter:
    """Compiled once per run; `is_accessory` is then a few regex searches."""

    def __init__(
        self,
        name: str,
        enabled: bool = True,
        vocabulary: Vocabulary | None = None,
    ):
        vocabulary = vocabulary or load_vocabulary()
        self.enabled = enabled and bool(vocabulary.accessories)
        if not self.enabled:
            return

        accessory = _alternation(vocabulary.accessories)
        product = _alternation(product_terms(name))
        for_phrase = _alternation(vocabulary.compatibility_phrases)
        bundle = _alternation(vocabulary.bundle_words)
        flags = re.IGNORECASE

        # An accessory word, then the product within four words:
        # "Cover per iPhone 17", "Protezione Schermo Privacy iPhone 17".
        self.accessory_before_product = re.compile(
            rf"\b{accessory}\b(?:\s+\S+){{0,4}}?\s+\b{product}\b", flags
        )
        # The title opens with an accessory word: "Custodia tattica ...".
        self.starts_with_accessory = re.compile(rf"^\W*{accessory}\b", flags)
        # "... per iPhone": the product named as a compatibility reference.
        self.accessory_for_product = re.compile(rf"\b{for_phrase}\s+\b{product}\b", flags)
        # The product leads and an extra is thrown in: "iPhone 17 + gadget".
        self.product_first_bundle = re.compile(
            rf"^\W*{product}\b.*?(?:\b{bundle}\b|\+).*?\b{accessory}\b", flags
        )

    def is_accessory(self, title: str) -> bool:
        """True only when the title's structure says accessory. Ambiguous stays."""
        if not self.enabled:
            return False
        title = title.strip()

        # Checked first: a bundle led by the product is the product being sold.
        if self.product_first_bundle.search(title):
            return False
        if self.accessory_before_product.search(title):
            return True
        if self.starts_with_accessory.search(title) and self.accessory_for_product.search(title):
            return True
        return False


def split_ads(ads: list[dict], filt: AccessoryFilter) -> tuple[list[dict], list[dict]]:
    kept, dropped = [], []
    for ad in ads:
        (dropped if filt.is_accessory(ad.get("title") or "") else kept).append(ad)
    return kept, dropped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ads", help="a JSON array of ads, e.g. a merged.json")
    parser.add_argument("--config", help="search config, for the product name and filter settings")
    parser.add_argument("--name", help="product name, when there is no config")
    parser.add_argument("-o", "--out", default="kept.json")
    parser.add_argument("--excluded", help="write the dropped ads here for review")
    parser.add_argument("--vocabulary", help=f"accessory word lists (default {DEFAULT_VOCABULARY})")
    args = parser.parse_args()

    name, enabled, vocab_path = args.name, True, args.vocabulary
    if args.config:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "search_parsing"))
        from build_urls import ConfigError, load_config

        try:
            config = load_config(args.config)
        except (FileNotFoundError, ConfigError) as exc:
            print(f"FAIL   {args.config}: {exc}", file=sys.stderr)
            return 1
        name = name or config["name"]
        enabled = config["filter_accessories"]
        vocab_path = vocab_path or config["exclude_vocabulary"]
    if not name:
        print("FAIL   need --name or --config to know what the product is", file=sys.stderr)
        return 1

    with open(args.ads, encoding="utf-8") as handle:
        ads = json.load(handle)
    print(f"read   {args.ads} · {len(ads)} ads")

    try:
        vocabulary = load_vocabulary(vocab_path)
    except VocabularyError as exc:
        print(f"FAIL   {exc}", file=sys.stderr)
        return 1

    kept, dropped = split_ads(ads, AccessoryFilter(name, enabled, vocabulary))
    print(f"       {len(kept)} kept · {len(dropped)} look like accessories")
    for ad in dropped:
        print(f"  drop {(ad.get('price') or 0):7.0f}  {ad.get('title', '')[:60]}")

    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(kept, ensure_ascii=False, indent=2) + "\n")
    print(f"saved  {args.out}")

    if args.excluded:
        with open(args.excluded, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(dropped, ensure_ascii=False, indent=2) + "\n")
        print(f"saved  {args.excluded}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
