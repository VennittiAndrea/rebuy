"""Tests for the keyword-in-the-ad-page filter. Nothing here fetches."""

from content_filter import extract_text, filter_by_content, keyword_pattern, matches

def ad(id="1", title="iPhone 17 256GB", link="https://www.subito.it/x-1.htm"):
    return {"id": id, "title": title, "link": link, "price": 700.0}


def pages(mapping):
    """A fetcher over a link -> body-text mapping. None means unreadable."""
    return lambda link: mapping[link]


# --------------------------------------------------------------------------
# Pulling the text out of a page
# --------------------------------------------------------------------------


def test_extract_text_reads_og_description():
    page = '<meta property="og:description" content="Vendo iPhone con garanzia Apple"/>'
    assert extract_text(page) == "Vendo iPhone con garanzia Apple"


def test_extract_text_unescapes_entities():
    """og:description is HTML-escaped, and apostrophes are common in Italian."""
    page = '<meta property="og:description" content="fattura d&#x27;acquisto &amp; scatola"/>'
    assert extract_text(page) == "fattura d'acquisto & scatola"


def test_extract_text_is_empty_when_the_tag_is_absent():
    assert extract_text("<html><body>nothing here</body></html>") == ""


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------


def test_match_is_case_insensitive():
    assert matches("GARANZIA APPLE", [keyword_pattern("garanzia")], False)


def test_match_tolerates_italian_endings():
    """The accessory filter's rule, reused: "perfetto" also finds "perfetta"."""
    pattern = keyword_pattern("perfetto")
    assert pattern.search("stato perfetta, mai caduto")
    assert pattern.search("condizioni perfette")


def test_match_respects_word_boundaries():
    assert not matches("garanzialand", [keyword_pattern("garanzia")], False)


def test_one_keyword_is_enough_unless_match_all():
    patterns = [keyword_pattern("garanzia"), keyword_pattern("fattura")]
    assert matches("con garanzia", patterns, False)
    assert not matches("con garanzia", patterns, True)
    assert matches("con garanzia e fattura", patterns, True)


# --------------------------------------------------------------------------
# Filtering a batch
# --------------------------------------------------------------------------


def test_ads_without_the_keyword_are_dropped():
    ads = [ad(id="a", link="a"), ad(id="b", link="b")]
    kept, dropped, unreadable = filter_by_content(
        ads, ["garanzia"], False,
        pages({"a": "venduto con garanzia 24 mesi", "b": "come nuovo"}),
    )
    assert [x["id"] for x in kept] == ["a"]
    assert [x["id"] for x in dropped] == ["b"]
    assert unreadable == []


def test_the_title_is_searched_too():
    """Sellers often put the decisive word in the title, and it is free."""
    kept, dropped, _ = filter_by_content(
        [ad(id="a", title="iPhone 17 garanzia Apple", link="a")],
        ["garanzia"], False, pages({"a": "nessun dettaglio"}),
    )
    assert len(kept) == 1 and dropped == []


def test_match_all_spans_title_and_body():
    kept, _, _ = filter_by_content(
        [ad(id="a", title="iPhone 17 garanzia", link="a")],
        ["garanzia", "fattura"], True, pages({"a": "con fattura d'acquisto"}),
    )
    assert len(kept) == 1


def test_no_keywords_means_no_filtering_and_no_fetching():
    def explode(link):
        raise AssertionError("must not fetch when there is nothing to match")

    kept, dropped, unreadable = filter_by_content([ad()], [], False, explode)
    assert len(kept) == 1 and dropped == [] and unreadable == []


def test_blank_keywords_are_ignored():
    def explode(link):
        raise AssertionError("must not fetch")

    kept, _, _ = filter_by_content([ad()], ["", "   "], False, explode)
    assert len(kept) == 1


# --------------------------------------------------------------------------
# When the page cannot be read
# --------------------------------------------------------------------------


def test_an_unreadable_page_keeps_the_ad():
    """A page that cannot be read is not evidence against the ad -- the same
    one-sided bias as the accessory filter and the cutoff."""
    kept, dropped, unreadable = filter_by_content(
        [ad(id="a", link="a")], ["garanzia"], False, pages({"a": None}),
    )
    assert [x["id"] for x in kept] == ["a"]
    assert dropped == [] and [x["id"] for x in unreadable] == ["a"]


def test_a_raising_fetch_keeps_the_ad(capsys):
    def boom(link):
        raise TimeoutError("timed out")

    kept, dropped, unreadable = filter_by_content(
        [ad(id="a")], ["garanzia"], False, boom, log=lambda m: print(m),
    )
    assert len(kept) == 1 and dropped == [] and len(unreadable) == 1
    assert "TimeoutError" in capsys.readouterr().out


def test_an_ad_without_a_link_is_kept():
    kept, dropped, unreadable = filter_by_content(
        [{"id": "a", "title": "iPhone 17"}], ["garanzia"], False, pages({}),
    )
    assert len(kept) == 1 and dropped == [] and len(unreadable) == 1


def test_one_unreadable_page_does_not_stop_the_others():
    ads = [ad(id="a", link="a"), ad(id="b", link="b"), ad(id="c", link="c")]
    kept, dropped, unreadable = filter_by_content(
        ads, ["garanzia"], False,
        pages({"a": None, "b": "con garanzia", "c": "senza nulla"}),
    )
    assert [x["id"] for x in kept] == ["a", "b"]
    assert [x["id"] for x in dropped] == ["c"]


def test_everything_is_partitioned():
    ads = [ad(id=str(i), link=str(i)) for i in range(4)]
    kept, dropped, _ = filter_by_content(
        ads, ["garanzia"], False,
        pages({"0": "garanzia", "1": "no", "2": None, "3": "garanzia"}),
    )
    assert len(kept) + len(dropped) == len(ads)


def test_order_is_preserved():
    ads = [ad(id="a", link="a"), ad(id="b", link="b"), ad(id="c", link="c")]
    kept, _, _ = filter_by_content(
        ads, ["garanzia"], False,
        pages({"a": "garanzia", "b": "no", "c": "garanzia"}),
    )
    assert [x["id"] for x in kept] == ["a", "c"]
