"""Reference extractors for the Amazon Product Dataset 2020 (PromptCloud sample).

Checked against the real CSV during EDA (on the 3,765-row slice: price parsed
99.6%, minimum age parsed 78.3%, ASIN extracted 100%). Use this as the starting
point for issue A5, then move the real code to
src/voice_aisle_agent/data/extractors.py with tests.

Key quirk: the Product Specification text often has its whitespace stripped, for
example "Manufacturerrecommendedage:36months-10years", so everything here is
whitespace-insensitive.

Run the self-test:  python docs/reference/age_parser_reference.py
"""
import re

PIECE_PATTERN = re.compile(r"(\d[\d,]*)\s*[- ]?(?:pieces?|pcs?)\b", re.IGNORECASE)
ASIN_URL_PATTERN = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})")
ASIN_SPEC_PATTERN = re.compile(r"ASIN\s*:\s*([A-Z0-9]{10})", re.IGNORECASE)


def parse_price(value):
    """Return the first number in a price string such as '$1,299.99', or None."""
    if value is None or value != value:  # None or NaN
        return None
    numbers = re.findall(r"\d+\.?\d*", str(value).replace(",", ""))
    return float(numbers[0]) if numbers else None


def min_age_years(spec):
    """Minimum recommended age in years, or None if the spec has no age.

    Handles: '4yearsandup', '4-8years', '36months-10years', '2-8months'
    (a unit that appears only at the end of the range). Months become years.
    """
    if not isinstance(spec, str):
        return None
    text = re.sub(r"\s+", "", spec)
    match = re.search(r"recommendedage:([^|]+)", text, re.IGNORECASE)
    if not match:
        return None
    age_text = match.group(1).lower()
    first = re.match(r"(\d+(?:\.\d+)?)(months?|years?)?", age_text)
    if not first:
        return None
    value, unit = float(first.group(1)), first.group(2)
    if unit is None:
        # No unit after the first number: look for the unit later in the range
        later = re.search(r"(months?|years?)", age_text)
        unit = later.group(1) if later else "years"
    return value / 12 if unit.startswith("month") else value


def piece_count(*texts):
    """First 'N pieces' style count found in the given texts (title first), or None."""
    for text in texts:
        if isinstance(text, str):
            match = PIECE_PATTERN.search(text)
            if match:
                return int(match.group(1).replace(",", ""))
    return None


def extract_asin(url, spec):
    """ASIN from the product URL, else from the specification text, else None."""
    if isinstance(url, str):
        match = ASIN_URL_PATTERN.search(url)
        if match:
            return match.group(1)
    if isinstance(spec, str):
        match = ASIN_SPEC_PATTERN.search(spec)
        if match:
            return match.group(1).upper()
    return None


def self_test() -> None:
    assert min_age_years("Manufacturerrecommendedage:4yearsandup") == 4
    assert min_age_years("Manufacturerrecommendedage:36months-6years") == 3
    assert min_age_years("Manufacturerrecommendedage:4-8years") == 4
    assert abs(min_age_years("Manufacturerrecommendedage:2-8months") - 2 / 12) < 1e-9
    assert min_age_years("Manufacturerrecommendedage:14yearsandup|Discontinuedbymanufacturer:Yes") == 14
    assert min_age_years("Manufacturer recommended age: 5 years and up") == 5  # spaces kept
    assert min_age_years("ProductDimensions:1x1x1inches") is None
    assert min_age_years(None) is None
    assert parse_price("$1,299.99") == 1299.99
    assert parse_price(None) is None
    assert piece_count("Jigsaw Puzzle, 1000-Piece") == 1000
    assert piece_count("No count here", "Set of 24 pcs") == 24
    assert extract_asin("https://www.amazon.com/dp/B07Q439GYK", None) == "B07Q439GYK"
    assert extract_asin(None, "x|ASIN: b07q439gyk|y") == "B07Q439GYK"
    print("self-test passed")


if __name__ == "__main__":
    self_test()
