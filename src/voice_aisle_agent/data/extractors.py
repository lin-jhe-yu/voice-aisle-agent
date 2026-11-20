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
from collections import Counter, defaultdict
from typing import Iterable, Mapping, Sequence

PIECE_PATTERN = re.compile(r"(\d[\d,]*)\s*[- ]?(?:pieces?|pcs?)\b", re.IGNORECASE)
ASIN_URL_PATTERN = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})")
ASIN_SPEC_PATTERN = re.compile(r"ASIN\s*:\s*([A-Z0-9]{10})", re.IGNORECASE)
_AGE_UNIT = r"((?:months?|mos?|years?|yrs?)(?![a-z]))"
AGE_TEXT_PATTERNS = (
    # "Ages 8 and up", "Ages 6+", "ages 5 to 10", "Ages 6-18 months", "for ages 3 to 36 months", "Ages 18 months+"
    re.compile(
        r"\bages?\s*(\d{1,2})\s*(?:(?:-|to)\s*\d{1,2}\s*" + _AGE_UNIT + r"?|" + _AGE_UNIT
        + r"?\s*(?:\+|(?:and|&)\s*(?:up|older|above)))",
        re.IGNORECASE,
    ),
    # "3+ years", "8 years and up", "18 months and up", "6+ months"
    re.compile(
        r"\b(\d{1,2})\s*\+?\s*" + _AGE_UNIT + r"\s*(?:and|&)\s*(?:up|older|above)|\b(\d{1,2})\s*\+\s*" + _AGE_UNIT,
        re.IGNORECASE,
    ),
)
_MAX_PIECES = 100_000


def _is_missing(value) -> bool:
    return value is None or value != value  # None or NaN


PRICE_PATTERN = re.compile(r"^\s*\$\s*(\d[\d,]*(?:\s*\.\s*\d+)?|\.\s*\d+)")


def parse_price(value) -> float | None:
    """The amount of a price string that STARTS with a dollar sign, such as '$1,299.99' or '$.99'.

    For a range ('$4.47 - $24.47') or a repeated price ('$24.99 $24.99') it is the first amount.
    Spaces inside the amount, a form seen in the data ('$ 9 . 99'), are ignored.
    Text that does not start with a dollar amount has no price: 'from 4 sellers', 'Total price:',
    'Currently unavailable.', and shipping text that mentions '$25.00' all give None. The older
    version took the first number anywhere and turned 'from 4 sellers' into $4.
    """
    if _is_missing(value):
        return None
    match = PRICE_PATTERN.match(str(value))
    return float(re.sub(r"[\s,]", "", match.group(1))) if match else None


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
    """Age stated in free text ('Ages 8 and up', '3+ years', 'Ages 6-18 months'), in years; None when not clearly stated.

    The unit may follow a range ('Ages 6-18 months' is 0.5 years, not 6); without a unit the age is in years.
    Only a second opinion: on this dataset it agrees with the specification for about 78% of the
    rows that have both, so it is not used to fill the min_age_years column.
    """
    for text in texts:
        if _is_missing(text):
            continue
        for pattern in AGE_TEXT_PATTERNS:
            match = pattern.search(str(text))
            if match:
                groups = [g for g in match.groups() if g]
                value = float(groups[0])
                unit = next((g.lower() for g in groups[1:] if not g.isdigit()), "years")
                return value / 12 if unit.startswith("mo") else value
    return None


def piece_count(*texts) -> int | None:
    """First 'N pieces' style count in the given texts; None when absent or absurd.

    The build passes only the title. Counts taken from About Product were wrong in about one case in
    four (cross-sold products, component counts, "300, 550, or 1500 piece puzzles" marketing text), so
    they are not used.
    """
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
_CONNECTORS = {"&", "and", "of", "for", "the", "n", "+"}
_EDGE_PUNCTUATION = " ,:;!.-\u2013\u2014()[]\"'"


def _norm_token(token: str) -> str:
    return token.strip(_EDGE_PUNCTUATION).casefold()


def _title_tokens(title) -> list[str]:
    """Title words with leading symbols removed and bare dashes dropped. Original capitalization is kept."""
    if _is_missing(title):
        return []
    words = re.sub(r"^[^A-Za-z0-9]+", "", str(title)).split()
    return [w for w in words if _norm_token(w)]


def _norm_phrase(tokens: Sequence[str]) -> str:
    return " ".join(_norm_token(t) for t in tokens)


def learn_brand_prefixes(
    titles: Iterable,
    *,
    min_count: int = 5,
    single_word_brands: Iterable[str] = (),
    multi_word_brands: Iterable[str] = (),
    skip_first_words: Iterable[str] = (),
    aliases: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Learn which leading phrases of product titles are brands.

    Returns {normalized phrase: brand as written}. Counting ignores capitalization and edge punctuation,
    so ALEX and Alex are one brand and "Patrol," and "Patrol" are one word.

    Rules:
    - A listed single word (`single_word_brands`, curated in config/slice.yaml) that starts at least
      `min_count` titles is a complete brand. It is never extended or dropped, so product lines
      ("LEGO City", "LEGO Technic") never replace "LEGO". Common words that begin titles of several makers
      ("My", "School", "Green") are deliberately not listed, so they are never a brand on their own.
    - A listed multi-word brand (`multi_word_brands`, for names a two-word rule cannot learn, such as
      "My Little Pony" or "Late for the Sky") is a brand whenever a title starts with it.
    - Any other brand is a two-word phrase that starts at least `min_count` titles ("Green Toys",
      "Hot Wheels"), unless its first word is a number ("1000 Piece"; "3B Scientific" is fine), is in `skip_first_words`
      ("The", "Wooden"), or is a listed single word. A learned two-word brand is complete: it is not extended
      by the next title word, so "Green Toys Dump Truck" gives "Green Toys", not "Green Toys Dump".
    - A two-word phrase ending in a connector ("Melissa &") is never a brand itself; each three-word phrase
      under it that starts at least `min_count` titles and does not end in a connector is ("Melissa & Doug").
    - Everything else is unknown (None).
    """
    token_lists = [_title_tokens(t) for t in titles]
    listed_single = {_norm_token(w) for w in single_word_brands}
    skip = {_norm_token(w) for w in skip_first_words}
    aliases_cf = {k.casefold(): v for k, v in (aliases or {}).items()}

    counts: Counter = Counter()
    surface: dict[str, Counter] = defaultdict(Counter)
    for tokens in token_lists:
        for n in range(1, min(3, len(tokens)) + 1):
            phrase = _norm_phrase(tokens[:n])
            counts[phrase] += 1
            surface[phrase][" ".join(t.strip(_EDGE_PUNCTUATION) for t in tokens[:n])] += 1

    def frequent(n: int, prefix: str = "") -> list[str]:
        return [
            p for p, c in counts.items()
            if c >= min_count and len(p.split()) == n and (not prefix or p.startswith(prefix + " "))
        ]

    table: dict[str, str] = {}

    def accept(phrase: str, written: str | None = None) -> None:
        brand = written or surface[phrase].most_common(1)[0][0]
        table[phrase] = aliases_cf.get(brand.casefold(), brand)

    for first in frequent(1):
        if first in listed_single:
            accept(first)
    for phrase in frequent(2):
        first, last = phrase.split()
        if first in listed_single or first in skip or not first[:1].isalnum() or re.fullmatch(r"[\d.,]+", first):
            continue
        if last in _CONNECTORS:
            for child in frequent(3, phrase):
                if child.split()[-1] not in _CONNECTORS:
                    accept(child)
        else:
            accept(phrase)

    title_phrases = [" ".join(_norm_token(t) for t in tokens) for tokens in token_lists]
    for written in multi_word_brands:
        tokens = _title_tokens(written)
        phrase = _norm_phrase(tokens)
        if len(tokens) > 1 and any(tp == phrase or tp.startswith(phrase + " ") for tp in title_phrases):
            accept(phrase, " ".join(t.strip(_EDGE_PUNCTUATION) for t in tokens))
    return table


def extract_brand(title, brands: Mapping[str, str]) -> str | None:
    """Brand for a title using the table from learn_brand_prefixes; None when unknown.

    The longest learned phrase that the title starts with wins, ignoring capitalization and punctuation:
    "Hot dog stand" does not become "Hot Wheels".
    """
    tokens = _title_tokens(title)
    if not tokens or not brands:
        return None
    longest = max(len(p.split()) for p in brands)
    for n in range(min(longest, len(tokens)), 0, -1):
        brand = brands.get(_norm_phrase(tokens[:n]))
        if brand is not None:
            return brand
    return None
