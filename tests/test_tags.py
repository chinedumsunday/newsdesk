from __future__ import annotations

from newsdesk.processing.tagging import tags_for

VALID = ["USD", "EUR", "GBP", "JPY", "CAD", "AUD", "NZD", "CHF", "CNY"]


def test_country_names_tag_currency():
    assert tags_for("US Inflation Rises to 3.4%", [], VALID) == ["USD"]
    assert tags_for("ECB holds rates; Lagarde speaks", [], VALID) == ["EUR"]


def test_pronoun_us_is_not_usd():
    assert tags_for("Join us for a look at Europe's tourism", [], VALID) == []


def test_word_boundaries():
    assert tags_for("Europe turmoil", [], VALID) == []


def test_llm_pairs_are_validated():
    assert tags_for("Dollar rises", ["EUR/USD", "XYZ"], VALID) == ["EUR", "USD"]


def test_topic_map_adds_currencies():
    assert tags_for("Crude jumps after supply cut", [], VALID, {"crude": ["CAD", "USD"]}) == ["CAD", "USD"]


def test_no_default_tags():
    assert tags_for("Local bakery wins award", [], VALID) == []


def test_only_valid_tags_returned():
    out = tags_for("Swiss franc and Chinese yuan move; Bitcoin up", ["BTC/USD"], VALID)
    assert set(out) <= set(VALID)
