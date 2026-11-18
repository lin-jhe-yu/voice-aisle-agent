# Extraction quality: age, brand, piece count, ASIN, features
Issue: [A5]   Owner: Teammate1   Date: 2026-11-17   Status: draft

## Question

How well do the extractors in `src/voice_aisle_agent/data/extractors.py` work on the real data, and where are they unreliable?

## Method

Ran the build on the 3,765-product slice and compared sources. Samples of 20 rows were read by Claude; **a teammate should read them again and sign off** before this note is marked final. Drawn with seed 11, before the alias `Basic` to `Basic Fun` was added to the configuration.

## Result

| Extractor | Coverage | Notes |
|---|---|---|
| Price | 99.6% | 16 rows have no price |
| Minimum age (from the specification) | 78.3% | Months are converted to years; formats such as `36months-10years`, `4-8years`, `1-11months` are handled |
| Piece count (title, then About Product) | 16.1% | Counts above 100,000 are ignored |
| ASIN (from the product URL) | 100% | The `Asin` column itself is empty |
| Features (About Product, boilerplate removed) | 96.5% | The fixed Amazon sentence is gone; two rows keep similar words written by the seller |
| Brand (leading phrase shared by at least 5 titles) | 52.5%, 146 distinct brands | Everything else stays null (unknown) |
| `rating`, `ingredients` | always null | Not in the data |

### Two sources for the age disagree

744 products have both a specification age and an age in the text (title or About Product).

| Measure | Value |
|---|---|
| The two ages agree within 9 months | 77.8% |
| Specification age at least 2 years lower than the text age | 86 products (11.6%) |
| Specification age at least 2 years higher than the text age | 26 products |
| Products whose specification age is under 1 year | 317 (8.4% of the slice) |
| ...of those, the text says 3 years or more | 41 |
| Rows with a text age and no specification age | 95 |

The specification gives the manufacturer's range for the whole listing, so its lower end can be far too low: a game listed as "6 months and up", a building set as "7 months to 15 years". The text age is therefore **not** used to fill `min_age_years` (it would add only 95 rows, and it disagrees with the specification in about one case in five). It is available as `min_age_years_from_text` for the age guardrail (B7) to use as a second opinion; a conservative rule is to use the higher of the two ages when both exist.

### Brand sample (20 titles with a brand)

14 are the maker (Springbok Puzzles, Fisher-Price, Hot Wheels, Wild Republic twice, Play-Doh, Didax Educational Resources, Crayola, Hampton Nautical, Steiff, Bendon, Darice, Funko, Melissa & Doug). 3 are a licence rather than a maker (Avengers, DC, Disney). 3 are cut short: `Mega` twice (the products are Mega Construx) and `Basic` (Basic Fun, now fixed by an alias). No wrong brand was seen; unknown brands stay null.

### Piece-count sample (20 titles with a count)

All 20 read as plausible against their title or About text (for example 1500 for a 1500-piece puzzle, 173 for a LEGO set, 2 for a pair of suction toys). Counts that come from About Product were not checked against the product pages.

## Decision or next step

1. A teammate confirms the two 20-row samples and sets the status to final.
2. Open a `contract-change` issue to add an `age_conflict` flag (specification age at least 2 years below the text age, or under 1 year while the text says 3 or more) to the products table, so the age guardrail does not have to re-parse text. Until then B7 can call `min_age_years_from_text` itself.
3. Grow the brand aliases in `config/slice.yaml` as wrong or cut-short brands turn up (for example `Mega`).
4. Price per piece exists for only 16% of products, mainly puzzles; do not promise it for other categories.
