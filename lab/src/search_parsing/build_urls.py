"""Step 0: turn a search configuration into the URLs to fetch.

Reads a YAML or JSON config describing what to hunt for, and writes one search
URL per line to a txt file, which fetch_html.py then consumes.

The config fans out: one URL per website x category. An empty website list
means subito; an empty category list means "Tutte le categorie".

Usage:
    python3 build_urls.py [search.yaml] [-o search_urls.txt]
"""

import argparse
import json
import sys
from dataclasses import dataclass
from urllib.parse import urlencode

SUBITO_BASE = "https://www.subito.it"

# subito's own slugs, read out of the page's __NEXT_DATA__ state:
# category.friendly == "usato" and geo.region.friendlyName == "italia" are what
# the unfiltered search resolves to.
ALL_CATEGORIES = "usato"
ALL_ITALY = "italia"

@dataclass(frozen=True)
class Search:
    """One fetch: which site, which category, and the URL that combines them.

    The orchestrator names its output files from site and category, so they
    travel with the URL rather than being re-derived from it.
    """

    site: str
    category: str
    url: str

# Every key the config may set, with the default applied when it is absent.
# Anything else is a typo and is rejected rather than silently ignored.
DEFAULTS = {
    "name": None,
    "website": [],
    "category": [],
    "keywords": [],
    # Accessory filtering. The vocabulary itself lives in its own file --
    # see lab/config/accessories.yaml and lab/docs/FILTERING.md.
    "filter_accessories": True,
    # Fetch each surviving ad's own page and keep only those whose text
    # contains `keywords` -- one request per ad, so it is off by default.
    "filter_content": False,
    # false -- one keyword is enough; true -- every keyword must appear.
    "content_match_all": False,
    # Path to an alternative accessory vocabulary; None uses the default file.
    "exclude_vocabulary": None,
    # Telegram notifications: true, false, or "mock" to write the messages to
    # a file instead of sending them. Credentials come from the environment,
    # never from here -- see lab/docs/NOTIFICATION.md.
    "notify": False,
    # Path to the small file holding `last_check`. Kept out of this config so
    # a run rewrites only that file -- see lab/docs/CUTOFF.md.
    "state_file": None,
    "area": ALL_ITALY,
    "reference_price": None,
    "price_min": None,
    "delivery": False,
    "title_only": False,
}


class ConfigError(Exception):
    """The config is unusable; the message says which key and why."""


def _slug(value: str) -> str:
    """'Emilia Romagna' -> 'emilia-romagna', matching subito's URL segments."""
    return "-".join(str(value).lower().split())


def _as_list(value, key: str) -> list:
    if value is None:
        return []
    if isinstance(value, str):  # a bare string is a one-element list
        return [value]
    if isinstance(value, list):
        return value
    raise ConfigError(f"'{key}' must be a list, got {type(value).__name__}")


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        if path.endswith((".yaml", ".yml")):
            try:
                import yaml
            except ImportError:
                raise ConfigError("YAML config needs pyyaml: pip install pyyaml")
            raw = yaml.safe_load(handle)
        else:
            raw = json.load(handle)

    if not isinstance(raw, dict):
        raise ConfigError("config must be a mapping of keys to values")

    unknown = set(raw) - set(DEFAULTS)
    if unknown:
        raise ConfigError(
            f"unknown key(s): {', '.join(sorted(unknown))} -- "
            f"expected one of: {', '.join(sorted(DEFAULTS))}"
        )

    config = {**DEFAULTS, **raw}
    if not config["name"]:
        raise ConfigError("'name' is required -- it is the product to search for")
    # isinstance, not `in (True, False, ...)`: Python counts 1 as equal to True,
    # so `notify: 1` would otherwise slip through as a boolean.
    if not (isinstance(config["notify"], bool) or config["notify"] == "mock"):
        raise ConfigError(f"'notify' must be true, false or \"mock\", not {config['notify']!r}")
    # isinstance, for the same reason as `notify`: Python counts 1 as True.
    if not isinstance(config["content_match_all"], bool):
        raise ConfigError(
            f"'content_match_all' must be true or false, not {config['content_match_all']!r}"
        )
    for key in ("website", "category", "keywords"):
        config[key] = _as_list(config[key], key)
    return config


def parse_area(area) -> dict:
    """Accept 'italia', a region name, or a mapping with province/city."""
    if isinstance(area, str):
        area = {"region": area}
    if not isinstance(area, dict):
        raise ConfigError("'area' must be a string or a mapping")

    parsed = {
        "region": _slug(area.get("region") or ALL_ITALY),
        "province": _slug(area.get("province") or ""),
        "city": _slug(area.get("city") or ""),
        "nearby": bool(area.get("include_nearby")),
    }
    if parsed["city"] and not parsed["province"]:
        raise ConfigError("'area.city' needs 'area.province' -- subito's URL is region/province/city")
    if parsed["region"] == ALL_ITALY and (parsed["province"] or parsed["nearby"]):
        raise ConfigError("'area.province' and 'area.include_nearby' need a region, not all of Italy")
    return parsed


def subito_url(config: dict, category: str, area: dict) -> str:
    region = area["region"] + ("-vicino" if area["nearby"] else "")
    segments = [f"annunci-{region}", "vendita", category]
    # region/vendita/category/province/city/
    segments += [s for s in (area["province"], area["city"]) if s]

    params = [("q", config["name"])]
    # Price bounds are a category filter: "Tutte le categorie" has no price
    # facet, so subito ignores ps/pe there. build_all() warns about it.
    if category != ALL_CATEGORIES:
        if config["price_min"] is not None:
            params.append(("ps", config["price_min"]))
        if config["reference_price"] is not None:
            params.append(("pe", config["reference_price"]))
    if config["title_only"]:
        params.append(("qso", "true"))
    if config["delivery"]:
        params.append(("shp", "true"))
    params.append(("order", "datedesc"))  # newest first, always

    return f"{SUBITO_BASE}/{'/'.join(segments)}/?{urlencode(params)}"


# One builder per site; adding ebay means adding its function here.
BUILDERS = {"subito": subito_url}
SUPPORTED_SITES = tuple(BUILDERS)


def build_all(config: dict) -> tuple[list[Search], list[str]]:
    """Return (searches, warnings). One Search per supported website x category."""
    warnings = []
    area = parse_area(config["area"])

    # dict.fromkeys de-duplicates while keeping the order written in the config;
    # a repeated entry would otherwise fetch twice and collide on output name.
    sites = list(dict.fromkeys(_slug(s) for s in config["website"])) or ["subito"]
    unsupported = [s for s in sites if s not in SUPPORTED_SITES]
    if unsupported:
        warnings.append(
            f"not implemented yet, skipped: {', '.join(unsupported)} "
            f"(supported: {', '.join(SUPPORTED_SITES)})"
        )
    sites = [s for s in sites if s in SUPPORTED_SITES]
    if not sites:
        raise ConfigError(f"no supported website in 'website' -- have {', '.join(SUPPORTED_SITES)}")

    categories = list(dict.fromkeys(_slug(c) for c in config["category"])) or [ALL_CATEGORIES]
    if categories == [ALL_CATEGORIES] and (
        config["reference_price"] is not None or config["price_min"] is not None
    ):
        warnings.append(
            "price bounds ignored: subito offers no price filter under "
            "'Tutte le categorie' -- set 'category' to use them"
        )
    if config["keywords"] and not config["filter_content"]:
        warnings.append(
            f"keywords are ignored ({', '.join(config['keywords'])}) -- they are not part of"
            " the URL, and 'filter_content' is false. Set it to search each ad's own page"
        )
    if config["filter_content"] and not config["keywords"]:
        warnings.append("'filter_content' is on but 'keywords' is empty -- nothing to match, "
                        "every ad is kept")

    searches = [
        Search(site, category, BUILDERS[site](config, category, area))
        for site in sites
        for category in categories
    ]
    return searches, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", nargs="?", default="search.yaml")
    parser.add_argument("-o", "--out", default="search_urls.txt")
    args = parser.parse_args()

    try:
        config = load_config(args.config)
        searches, warnings = build_all(config)
    except FileNotFoundError:
        print(f"FAIL   {args.config} not found", file=sys.stderr)
        return 1
    except ConfigError as exc:
        print(f"FAIL   {args.config}: {exc}", file=sys.stderr)
        return 1

    print(f"read   {args.config}")
    print(f"       \"{config['name']}\" · {len(searches)} search URL(s)")

    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write("".join(s.url + "\n" for s in searches))
    print(f"saved  {args.out}")

    for warning in warnings:
        sys.stdout.flush()
        print(f"WARN   {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
