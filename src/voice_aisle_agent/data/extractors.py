"""Field extractors for the Amazon Product Dataset 2020 (issue A5).

Everything here is a pure function over text, so it can be tested without the dataset.
Known quirks of this dataset:
- Product Specification text often has its whitespace stripped, for example
  "Manufacturerrecommendedage:36months-10years", so parsing is whitespace-insensitive.
- The `Asin` column is empty; the ASIN is in the product URL.
- Brand, rating, and ingredients columns are empty; brand is guessed from titles, the rest stay null.
- The age in the specification is the manufacturer's range for the whole listing, so it can be
  far below the real audience (a game listed as "6 months and up"). Use the text-based age as a
  second opinion when safety matters (see min_age_years_from_text).
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Iterable, Mapping, Sequence

PIECE_PATTERN = re.compile(r"(\d[\d,]*)\s*[- ]?(?:pieces?|pcs?)\b", re.IGNORECASE)
ASIN_URL_PATTERN = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})")
ASIN_SPEC_PATTERN = re.compile(r"ASIN\s*:\s*([A-Z0-9]{10})", re.IGNORECASE)
AGE_TEXT_PATTERNS = (
    re.compile(r"\bages?\s*(\d{1,2})\s*(?:\+|\s*(?:and|&)\s*up|\s*years?\s*(?:and|&)\s*up|\s*(?:to|-)\s*\d{1,2})", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})\s*\+?\s*(?:years?|yrs?)\s*(?:and|&)\s*(?:up|older|above)|\b(\d{1,2})\s*\+\s*(?:years?|yrs?)", re.IGNORECASE),
)
_MAX_PIECES = 100_000


def _is_missing(value) -> bool:
    return value is None or value != value  # None or NaN


def parse_price(value) -> float | None:
    """First number in a price string such as '$1,299.99'; None when there is none."""
    if _is_missing(value):
        return None
    numbers = re.findall(r"\d+\.?\d*", str(value).replace(",", ""))
    return float(numbers[0]) if numbers else None


def min_age_years(spec) -> float | None:
    """Minimum recommended age in years from the Product Specification text; None when absent.

    Handles '4yearsandup', '4-8years', '36months-10years', '2-8months' (the unit may appear only at
    the end of the range). Months are converted to years.
    """
    if _is_missing(spec):
        return None
    text = re.sub(r"\s+", "", str(spec))
    match = re.search(r"recommendedage:([^|]+)", text, re.IGNORECASE)
    if not match:
        return None
    age_text = match.group(1).lower()
    first = re.match(r"(\d+(?:\.\d+)?)(months?|years?)?", age_text)
    if not first:
        return None
    value, unit = float(first.group(1)), first.group(2)
    if unit is None:
        later = re.search(r"(months?|years?)", age_text)
        unit = later.group(1) if later else "years"
    return value / 12 if unit.startswith("month") else value


def min_age_years_from_text(*texts) -> float | None:
    """Age stated in free text ('Ages 8 and up', '3+ years'); None when not clearly stated.

    Only a second opinion: on this dataset it agrees with the specification for about 78% of the
    rows that have both, so it is not used to fill the min_age_years column.
    """
    for text in texts:
        if _is_missing(text):
            continue
        for pattern in AGE_TEXT_PATTERNS:
            match = pattern.search(str(text))
            if match:
                digits = next(g for g in match.groups() if g)
                return float(digits)
    return None


def piece_count(*texts) -> int | None:
    """First 'N pieces' style count in the given texts (title first); None when absent or absurd."""
    for text in texts:
        if _is_missing(text):
            continue
        match = PIECE_PATTERN.search(str(text))
        if match:
            count = int(match.group(1).replace(",", ""))
            if 0 < count <= _MAX_PIECES:
                return count
    return None


def extract_asin(url, spec=None) -> str | None:
    """ASIN from the product URL, else from the specification text, else None."""
    if not _is_missing(url):
        match = ASIN_URL_PATTERN.search(str(url))
        if match:
            return match.group(1)
    if not _is_missing(spec):
        match = ASIN_SPEC_PATTERN.search(str(spec))
        if match:
            return match.group(1).upper()
    return None


def clean_features(text, boilerplate: Sequence[str] = ()) -> str | None:
    """About Product without boilerplate sentences, with whitespace collapsed; None when empty."""
    if _is_missing(text):
        return None
    cleaned = str(text)
    for sentence in boilerplate:
        cleaned = re.sub(re.escape(sentence), " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" |")
    cleaned = re.sub(r"(\s*\|\s*){2,}", " | ", cleaned)
    return cleaned or None


def price_flags(price: float | None, high: float, low: float) -> tuple[bool, bool]:
    """(price_outlier, price_missing). An outlier is a price above `high` or below `low`."""
    if price is None:
        return False, True
    return (price > high or price < low), False


def price_per_piece(price: float | None, pieces: int | None) -> float | None:
    if price is None or not pieces:
        return None
    return round(price / pieces, 2)


# ---------------------------------------------------------------------------------------
# Brand from the title
# ---------------------------------------------------------------------------------------
def _title_tokens(title) -> list[str]:
    if _is_missing(title):
        return []
    return re.sub(r"^[^A-Za-z0-9]+", "", str(title)).split()


def _strip_punctuation(phrase: str) -> str:
    return phrase.strip(" ,:;!.-–—()[]\"'")


def learn_brand_prefixes(
    titles: Iterable,
    *,
    min_count: int = 5,
    max_words: int = 3,
    extend_ratio: float = 0.8,
    generic_single_words: Iterable[str] = (),
    aliases: Mapping[str, str] | None = None,
) -> dict[str, tuple[str, str]]:
    """Map each frequent first word to (leading phrase, brand) shared by most titles starting with it.

    A phrase is extended by one word while at least `extend_ratio` of the titles that share the
    shorter phrase also share the longer one. First words that start fewer than `min_count` titles
    get no brand. Single generic words (for example "The") never become a brand on their own.
    """
    token_lists = [_title_tokens(t) for t in titles]
    generic = {w.lower() for w in generic_single_words}
    aliases = dict(aliases or {})
    prefix_counts: list[Counter] = [Counter() for _ in range(max_words + 1)]
    for tokens in token_lists:
        for n in range(1, min(max_words, len(tokens)) + 1):
            prefix_counts[n][" ".join(tokens[:n])] += 1

    brands: dict[str, tuple[str, str]] = {}
    for first_word, count in prefix_counts[1].items():
        if count < min_count:
            continue
        phrase, phrase_count = first_word, count
        for n in range(2, max_words + 1):
            candidates = [(p, c) for p, c in prefix_counts[n].items() if p.startswith(phrase + " ")]
            if not candidates:
                break
            best, best_count = max(candidates, key=lambda pc: pc[1])
            if best_count / phrase_count >= extend_ratio and best_count >= min_count:
                phrase, phrase_count = best, best_count
            else:
                break
        brand = _strip_punctuation(phrase)
        brand = aliases.get(brand, brand)
        if " " not in brand and brand.lower() in generic:
            continue
        if brand:
            brands[first_word] = (phrase, brand)
    return brands


def extract_brand(title, brands: Mapping[str, tuple[str, str]]) -> str | None:
    """Brand for a title using the table from learn_brand_prefixes; None when unknown.

    The title has to start with the whole learned phrase (ignoring case and punctuation), not only
    with its first word: "Hot dog stand" does not become "Hot Wheels".
    """
    tokens = _title_tokens(title)
    if not tokens or tokens[0] not in brands:
        return None
    phrase, brand = brands[tokens[0]]
    phrase_words = phrase.split()
    wanted = [_strip_punctuation(w).casefold() for w in phrase_words]
    actual = [_strip_punctuation(w).casefold() for w in tokens[: len(phrase_words)]]
    return brand if actual == wanted else None
