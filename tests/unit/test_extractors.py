"""Extractors, tested on the real text formats seen in the dataset (no data files needed)."""
import math

import pytest

from voice_aisle_agent.data import extractors as ex


# ---- price ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [("$1,299.99", 1299.99), ("$12.49", 12.49), ("12", 12.0), ("$9.99 - $14.99", 9.99), (None, None), (float("nan"), None), ("see price", None), ("", None)],
)
def test_parse_price(raw, expected):
    assert ex.parse_price(raw) == expected


def test_price_flags_and_price_per_piece():
    assert ex.price_flags(None, 200, 1) == (False, True)
    assert ex.price_flags(872.0, 200, 1) == (True, False)
    assert ex.price_flags(0.5, 200, 1) == (True, False)
    assert ex.price_flags(200.0, 200, 1) == (False, False)  # the limits themselves are not outliers
    assert ex.price_per_piece(12.99, 500) == 0.03
    assert ex.price_per_piece(None, 500) is None and ex.price_per_piece(12.99, None) is None and ex.price_per_piece(12.99, 0) is None


# ---- minimum age from the specification ------------------------------------------------
@pytest.mark.parametrize(
    "spec,expected",
    [
        ("Manufacturerrecommendedage:4yearsandup", 4.0),
        ("Manufacturerrecommendedage:36months-10years", 3.0),
        ("Manufacturerrecommendedage:4-8years", 4.0),
        ("Manufacturerrecommendedage:6-6years", 6.0),
        ("Manufacturerrecommendedage:18month-3years", 1.5),
        ("Manufacturerrecommendedage:14yearsandup|Discontinuedbymanufacturer:Yes", 14.0),
        ("Manufacturer recommended age: 5 years and up", 5.0),  # spaces kept
        ("ASIN:B0XXXXXXXX|Manufacturerrecommendedage:4monthsandup", 4 / 12),
        ("Manufacturerrecommendedage:1-11months", 1 / 12),  # the unit appears only at the end
        ("ProductDimensions:1x1x1inches", None),
        (None, None),
        (float("nan"), None),
    ],
)
def test_min_age_years(spec, expected):
    got = ex.min_age_years(spec)
    if expected is None:
        assert got is None
    else:
        assert math.isclose(got, expected, rel_tol=1e-9)


def test_age_from_text_is_a_second_opinion_only():
    assert ex.min_age_years_from_text("Great game for the family. Ages 8 and up") == 8.0
    assert ex.min_age_years_from_text("Suitable for 3+ years") == 3.0
    assert ex.min_age_years_from_text("Best for ages 5 to 10") == 5.0
    assert ex.min_age_years_from_text("A soft plush bear") is None
    assert ex.min_age_years_from_text(None, "Ages 6+") == 6.0  # first text with a clear age wins


# ---- piece count -----------------------------------------------------------------------
@pytest.mark.parametrize(
    "texts,expected",
    [
        (("Classic Jigsaw Puzzle, 1000-Piece",), 1000),
        (("Building Set 1,250 pieces",), 1250),
        (("No count here", "Set of 24 pcs"), 24),  # title first, then About Product
        (("Mega Set 999999999 pieces",), None),    # absurd values are ignored
        (("0 pieces",), None),
        (("Plush bear",), None),
        ((None, float("nan")), None),
    ],
)
def test_piece_count(texts, expected):
    assert ex.piece_count(*texts) == expected


# ---- ASIN ------------------------------------------------------------------------------
def test_extract_asin():
    assert ex.extract_asin("https://www.amazon.com/dp/B07Q439GYK", None) == "B07Q439GYK"
    assert ex.extract_asin("https://www.amazon.com/Some-Title/dp/B07Q439GYK/ref=sr_1_1", None) == "B07Q439GYK"
    assert ex.extract_asin(None, "x|ASIN: b07q439gyk|y") == "B07Q439GYK"
    assert ex.extract_asin("https://www.amazon.com/", None) is None
    assert ex.extract_asin(None, None) is None


# ---- About Product cleaning ------------------------------------------------------------
BOILER = ["Make sure this fits by entering your model number."]


def test_clean_features_removes_boilerplate_and_tidies_separators():
    raw = "Make sure this fits by entering your model number. | Soft and cuddly |  | Machine washable  "
    assert ex.clean_features(raw, BOILER) == "Soft and cuddly | Machine washable"
    assert ex.clean_features("make sure this fits by entering your model number.", BOILER) is None
    assert ex.clean_features(None, BOILER) is None
    assert ex.clean_features("Plain text", BOILER) == "Plain text"


# ---- brand from the title --------------------------------------------------------------
TITLES = (
    ["Melissa & Doug Scratch Art Set"] * 6 + ["Melissa & Doug Puzzle"] * 4
    + ["Hot Wheels Car"] * 5 + ["Hot Wheels Truck"] * 4
    + ["Little Tikes Slide"] * 3 + ["Little Buddy Bear"] * 3 + ["Little Pony Doll"] * 2
    + ["Funko Pop! Disney Figure"] * 4 + ["Funko Pop! Star Wars Figure"] * 3
    + ["Lauri Alphabet Cubes"] * 2 + ["Lauri Fun Puzzle"] * 2 + ["Lauri Peg Board"]
    + ["Quoridor"]
)


@pytest.fixture
def brands():
    return ex.learn_brand_prefixes(
        TITLES, min_count=5, max_words=3, extend_ratio=0.8,
        generic_single_words=["The", "Little"], aliases={"Funko Pop": "Funko"},
    )


def test_brand_phrase_is_extended_while_titles_agree(brands):
    assert ex.extract_brand("Melissa & Doug Wooden Blocks", brands) == "Melissa & Doug"
    assert ex.extract_brand("Hot Wheels Rally Car", brands) == "Hot Wheels"
    assert ex.extract_brand("Lauri Fun Puzzle", brands) == "Lauri"   # titles disagree after the first word


def test_alias_generic_words_and_rare_first_words(brands):
    assert ex.extract_brand("Funko Pop! Marvel Figure", brands) == "Funko"   # alias fixes the product line
    assert ex.extract_brand("Little Tikes Climber", brands) is None           # generic single word is no brand
    assert ex.extract_brand("Quoridor", brands) is None                      # fewer than min_count titles
    assert ex.extract_brand("", brands) is None and ex.extract_brand(None, brands) is None


def test_brand_needs_the_title_to_really_start_with_it(brands):
    assert ex.extract_brand("Hot dog stand toy", brands) is None  # first word matches, phrase does not
