"""Extractors, tested on the real text formats seen in the dataset (no data files needed)."""
import math

import pytest

from voice_aisle_agent.data import extractors as ex


# ---- price ----------------------------------------------------------------------------
SHIPPING_TEXT = (
    "FREE Shipping Get free shipping Free 5-8 business-day shipping within the U.S. when you order $25.00 of "
    "eligible items sold or fulfilled by Amazon. Or get 4-5 business-day shipping on this item for $5.99 ."
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("$1,299.99", 1299.99), ("$12.49", 12.49), ("$.99", 0.99), ("$ 7.50", 7.5),
        ("$9.99 - $14.99", 9.99), ("$24.99 $24.99", 24.99), ("$9.99 $ 9 . 99", 9.99), ("$4.47 - $24.47", 4.47),
        ("$ 9 . 99", 9.99), ("$ 9 . 99 $9.99", 9.99),  # the spaced form appears as the second copy in the data
        ("12", None), ("see price", None), ("", None), (None, None), (float("nan"), None),
        # text that is not a price, found in the real data: the old parser turned these into $4, $8, and $5
        ("from 4 sellers", None), ("from 8 sellers", None), ("Total price:", None), ("Currently unavailable.", None),
        (SHIPPING_TEXT, None),
    ],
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


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Ages 6-18 months", 0.5),            # the unit after a range applies to its lower end
        ("for ages 3 to 36 months", 0.25),
        ("Ages 18 months+", 1.5),
        ("Suitable for 18 months and up", 1.5),
        ("Great for 6+ months", 0.5),
        ("Ages 3 - 5 Years", 3.0),
        ("Ages 4 years and up", 4.0),
        ("ages 5 to 10", 5.0),                # no unit means years
        ("Ages 3 more fun", None),            # "mo" inside a word is not a unit, and "Ages 3" alone is not clear
    ],
)
def test_age_from_text_reads_month_units(text, expected):
    got = ex.min_age_years_from_text(text)
    assert got == expected if expected is None else math.isclose(got, expected)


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
    ["Melissa & Doug Scratch Art Set"] * 6 + ["Melissa & Doug Puzzle"] * 4            # always followed by "& Doug"
    + ["LEGO Classic Set"] * 3 + ["LEGO City Fire Truck"] * 3 + ["Lego Technic Car"] * 2   # listed single word, product lines, other case
    + ["Green Toys Dump Truck"] * 5 + ["Green Couch Pillow"] * 3 + ["Green Science Kit"] * 3  # "Green" starts titles of several makers
    + ["ALEX Toys Art"] * 5 + ["Alex Spa Kit"] * 4                                        # capitalization
    + ["Hot Wheels Car"] * 5 + ["Hot Wheels Truck"] * 4 + ["Hot dog stand"]
    + ["Paw Patrol, Chase"] * 3 + ["Paw Patrol Marshall"] * 3                             # "Patrol," and "Patrol"
    + ["The Game Alpha"] * 6 + ["Quoridor"]
    + ["Buffalo Games - Alpha One"] * 3 + ["Buffalo Games - Beta Two"] * 3                # a bare dash in the title
    + ["B. toys Bear"] * 3 + ["B toys Cat"] * 3
)


@pytest.fixture
def brands():
    return ex.learn_brand_prefixes(
        TITLES, min_count=5,
        single_word_brands=["LEGO", "Alex"], skip_first_words=["The"], aliases={"B toys": "B. toys"},
    )


def test_a_learned_two_word_brand_is_not_extended_by_product_words():
    titles = ["Green Toys Dump Truck"] * 5 + ["Green Toys Boat"]
    table = ex.learn_brand_prefixes(titles, min_count=5)
    assert ex.extract_brand("Green Toys Big Truck", table) == "Green Toys"
    assert ex.extract_brand("Green Toys Dump Truck", table) == "Green Toys"   # not "Green Toys Dump"
    titles = ["Hot Wheels Monster Truck A"] * 9 + ["Hot Wheels Car"]
    assert ex.extract_brand("Hot Wheels Monster Truck B", ex.learn_brand_prefixes(titles)) == "Hot Wheels"


def test_an_incomplete_name_ending_in_a_connector_is_not_kept():
    titles = ["Melissa & Doug Puzzle"] * 6 + ["Melissa & Dolls Kit"]
    table = ex.learn_brand_prefixes(titles, min_count=5)
    assert ex.extract_brand("Melissa & Doug Blocks", table) == "Melissa & Doug"
    assert ex.extract_brand("Melissa & Dolls Kit", table) is None   # "Melissa &" alone is not a brand


def test_a_connector_phrase_is_completed_even_when_titles_disagree():
    titles = ["Melissa & Doug A"] * 6 + ["Melissa & Dolls"] * 4
    table = ex.learn_brand_prefixes(titles, min_count=5)
    assert "melissa &" not in table
    assert ex.extract_brand("Melissa & Doug B", table) == "Melissa & Doug"
    assert ex.extract_brand("Melissa & Dolls x", table) is None


def test_a_listed_single_word_survives_its_product_lines():
    titles = ["LEGO City Fire Truck"] * 8 + ["LEGO Technic Car"] * 2
    table = ex.learn_brand_prefixes(titles, min_count=5, single_word_brands=["LEGO"])
    assert table == {"lego": "LEGO"}
    assert ex.extract_brand("LEGO Technic Car", table) == "LEGO"
    assert ex.extract_brand("LEGO City Fire Truck", table) == "LEGO"


def test_numbers_and_generic_words_are_not_brands():
    titles = ["1000 Piece Jigsaw Puzzle A"] * 3 + ["1000 Piece Puzzle B"] * 3 + ["Wooden Puzzle X"] * 5
    table = ex.learn_brand_prefixes(titles, min_count=5, skip_first_words=["Wooden"])
    assert table == {}
    assert ex.extract_brand("1000 Piece Puzzle C", table) is None
    assert ex.extract_brand("Wooden Puzzle X", table) is None
    assert ex.learn_brand_prefixes(["3B Scientific Model"] * 5, min_count=5) == {"3b scientific": "3B Scientific"}


def test_multi_word_brands_are_taken_as_listed():
    titles = ["My Little Pony Rainbow Dash"] * 2 + ["My Little Kitchen"] * 5 + ["Late for the Sky Monopoly"]
    table = ex.learn_brand_prefixes(
        titles, min_count=5, skip_first_words=["My"], multi_word_brands=["My Little Pony", "Late for the Sky"]
    )
    assert ex.extract_brand("My Little Pony Fluttershy", table) == "My Little Pony"
    assert ex.extract_brand("My Little Kitchen", table) is None       # "My" is skipped, so "My Little" is not learned
    assert ex.extract_brand("Late for the Sky Bingo", table) == "Late for the Sky"
    assert "jc toys" not in ex.learn_brand_prefixes(titles, multi_word_brands=["JC Toys"])  # no title starts with it


def test_a_phrase_is_extended_while_titles_agree(brands):
    assert ex.extract_brand("Melissa & Doug Wooden Blocks", brands) == "Melissa & Doug"
    assert ex.extract_brand("Hot Wheels Rally Car", brands) == "Hot Wheels"


def test_a_listed_single_word_ignores_case_and_keeps_product_lines_out(brands):
    assert ex.extract_brand("LEGO Friends Heartlake", brands) == "LEGO"      # "LEGO City" does not replace "LEGO"
    assert ex.extract_brand("Lego Technic Car", brands) == "LEGO"
    assert ex.extract_brand("lego something", brands) == "LEGO"
    assert ex.extract_brand("ALEX Toys Paint", brands) == ex.extract_brand("Alex Jr Beads", brands)  # one brand, one spelling


def test_a_first_word_shared_by_several_makers_is_never_a_brand_alone(brands):
    assert ex.extract_brand("Green Toys Big Truck", brands) == "Green Toys"   # the two-word phrase is frequent enough
    assert ex.extract_brand("Green Couch Pillow", brands) is None             # "Green" alone is not a brand
    assert ex.extract_brand("Green Science Kit", brands) is None


def test_phrases_ignore_edge_punctuation_and_bare_dashes(brands):
    assert ex.extract_brand("Paw Patrol Skye", brands) == "Paw Patrol"        # "Patrol," and "Patrol" are one word
    brand = ex.extract_brand("Buffalo Games - Puzzle Three", brands)
    assert brand == "Buffalo Games" and brand == brand.strip()


def test_skipped_first_words_unknown_names_and_aliases(brands):
    assert ex.extract_brand("The Game Beta", brands) is None
    assert ex.extract_brand("Quoridor", brands) is None
    assert ex.extract_brand("", brands) is None and ex.extract_brand(None, brands) is None
    assert ex.extract_brand("B toys Dog", brands) == "B. toys"


def test_brand_needs_the_title_to_really_start_with_the_whole_phrase(brands):
    assert ex.extract_brand("Hot dog stand toy", brands) is None
