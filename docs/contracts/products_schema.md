# Products schema
Issue: [A3]   Owner: Teammate3   Date: 2026-11-17   Status: draft

The columns of `data/processed/products.parquet` (built by issue A4) and the `product` object returned by `rag.search`. The machine-readable version is `product.schema.json`; the contract tests check the fixtures against it.

## Fields

| Field | Type | Null? | Meaning and rule |
|---|---|---|---|
| `doc_id` | string | no | The dataset's `Uniq Id`. This is the id used in every private citation. Fixtures use an `fx-` prefix so they cannot be confused with real ids |
| `title` | string | no | `Product Name` |
| `sub_category` | string | no | Level 1 of the category path; one of the 10 names in `config/slice.yaml` |
| `category_path` | string | no | The full category string from the dataset |
| `price` | number | yes | `Selling Price` in USD, parsed to a number; null when missing |
| `price_outlier` | boolean | no | True when `price` is above 200 or below 1 |
| `price_missing` | boolean | no | True when `price` is null |
| `min_age_years` | number | yes | Minimum recommended age in years, months converted (36 months = 3); null when unknown (about 22% of products) |
| `piece_count` | integer | yes | From the title only; **null for most products** (found for about 13%, so null is the normal case). Counts in About Product are not read (#60) |
| `price_per_piece` | number | yes | `round(price / piece_count, 2)` when both exist, otherwise null |
| `brand` | string | yes | Extracted from the title; **null means unknown** (the UI shows "unknown") |
| `rating` | null | always null | The dataset has no ratings. Kept only because the assignment's target schema has the column. A rating can only come from `web.search` with a source link |
| `ingredients` | null | always null | The dataset has no ingredients. Same reason |
| `features_text` | string | no | `About Product` (an empty string when the product has none or nothing is left after cleaning, about 3.5% of rows; never null) with the fixed sentence "Make sure this fits by entering your model number." removed; this is the text that gets embedded together with the title |
| `asin` | string | yes | Extracted from `Product Url` (`/dp/<ASIN>`) |
| `product_url` | string | no | `Product Url` |

## Rules

1. All rows stay in the table. `price_outlier` and `price_missing` are flags, not deletions. `rag.search` excludes flagged products unless `include_flagged` is true.
2. `min_age_years` is not a safety guarantee. Unknown age stays null. By default `rag.search` keeps unknown-age products in the results; for a child under 3, or when a small-parts concern is flagged, the guardrail (issue B7) removes them or warns.
3. Never fill `brand`, `rating`, or `ingredients` with guesses. Null is the honest value.
4. Fixtures (`fixtures/products_sample.json`) are invented products with realistic shape. They are not rows from the dataset.

## Open questions for review

- Should `category_path` stay a single string or be split into levels?
- Do we want `image_url` for the UI? Not included in this draft.
- Is `price_per_piece` worth keeping while only about 13% of products have a piece count (mainly puzzles)?
